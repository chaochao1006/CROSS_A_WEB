"""Daily same-close limit-up watchlist with buy-only Supertrend alerts."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time

import akshare as ak
import pandas as pd
import requests

from market_data_fallback import _daily_block
from super_trend_core import a_trade_dates, completed_prices, calculate_supertrend, session_context, normalize, validate_daily, ROOT
from run_monitor import save_json, require_fresh_coverage


def validate_limit_pool(payload):
    if not isinstance(payload, dict):
        raise ValueError('Malformed historical limit-up response')
    data = payload.get('data')
    if not isinstance(data, dict) or not isinstance(data.get('pool'), list):
        raise ValueError('Historical limit-up pool unavailable')
    rows = data['pool']
    if not rows:
        raise ValueError('Empty pool; historical completeness cannot be confirmed')
    codes = [row['c'] for row in rows]
    if len(codes) != len(set(codes)) or int(data.get('tc', -1)) != len(codes):
        raise ValueError('Limit-up pool contains duplicates or does not match total count')
    return rows


def fetch_limit_pool(day, audit_dir):
    path = audit_dir / f'limit-up-{day}.json'
    payload = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding='utf-8'))
            validate_limit_pool(cached)
            payload = cached
        except (OSError, ValueError, KeyError, TypeError):
            pass  # Never silently deduplicate an incomplete cached response.
    if payload is None:
        for attempt in range(3):
            try:
                response = requests.get('https://push2ex.eastmoney.com/getTopicZTPool',
                    params={'ut':'7eea3edcaed734bea9cbfc24409ed989', 'dpt':'wz.ztzt',
                            'Pageindex':0, 'pagesize':10000, 'sort':'fbt:asc',
                            'date':day.replace('-', ''), '_':time.time_ns()}, timeout=25)
                response.raise_for_status()
                payload = response.json()
                validate_limit_pool(payload)
                path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
                break
            except (requests.RequestException, ValueError, KeyError, TypeError):
                if attempt == 2:
                    raise
                time.sleep(1)
    rows = validate_limit_pool(payload)
    # Positive allow-list excludes STAR, ChiNext and Beijing securities.
    main = {r['c']:r for r in rows if r['c'].startswith(('000','001','002','003','600','601','603','605'))}
    return main, {'requested_date':day, 'response_qdate':payload['data'].get('qdate'),
                  'source_count':len(rows), 'source_unique_count':len(rows),
                  'count_verified':True, 'main_board_count':len(main)}


def sina_completed_prices(ticker, expected):
    """Use complete adjusted history when the usual adjusted feed lags."""
    symbol = ('sh' if ticker.startswith('6') else 'sz')+ticker
    params = {'symbol':symbol, 'start_date':'20160101', 'end_date':expected.replace('-', '')}
    prices = normalize(ak.stock_zh_a_daily(**params, adjust='hfq'), expected)
    validate_daily(prices)
    if prices.index[-1] != pd.Timestamp(expected):
        raise ValueError('Sina also lacks the target completed session')
    raw = _daily_block(symbol, expected, expected, '')
    if raw.empty or raw.index[-1] != pd.Timestamp(expected):
        raw = normalize(ak.stock_zh_a_daily(**{**params, 'start_date':params['end_date']}, adjust=''), expected)
    validate_daily(raw)
    if raw.index[-1] != pd.Timestamp(expected):
        raise ValueError('Cannot align adjusted history with the target raw close')
    scale = float(raw.iloc[-1].Close / prices.iloc[-1].Close)
    if not 0 < scale < float('inf'):
        raise ValueError('Invalid Sina adjustment normalization factor')
    prices[['Open','High','Low','Close']] *= scale
    validate_daily(prices)
    return prices, '新浪财经 daily hfq（完整历史）', '后复权全历史归一至目标日原始收盘价；不拼接不同复权口径的单根K线'


def resolve_as_of(as_of=None, now=None):
    closed, _ = session_context('A', now)
    if as_of is not None and pd.Timestamp(as_of) > pd.Timestamp(closed):
        raise ValueError('Requested date is not a completed A-share session')
    return as_of or closed


def save_results(output, snapshot):
    if snapshot['mode'] == 'historical-trial':
        save_json(output / f"trial-{snapshot['as_of']}.json", snapshot)
        save_json(output / 'trial.json', snapshot)
        return
    # Only current-session buy events enter the daily alert history. A buy
    # found by the three-session lookback is not a new event today.
    history_path = output / 'history.json'
    try:
        previous = json.loads(history_path.read_text(encoding='utf-8'))
        old = previous.get('records', []) if previous.get('schema_version') == 2 else []
    except (OSError, ValueError):
        old = []
    events = {(r['ticker'], r['data_date']):r for r in old if r.get('signal') == '买入'}
    for row in snapshot['triggers']:
        events[(row['ticker'], row['data_date'])] = row
    history = sorted(events.values(), key=lambda r:(r['data_date'], r['ticker']), reverse=True)
    save_json(history_path, {'module':'st-limit','schema_version':2,
                            'updated_at':snapshot['generated_at_cn'], 'records':history[:3000]})
    save_json(output / 'latest.json', snapshot)


def run_trial(as_of, output, *, now=None, mode='historical-trial'):
    as_of = resolve_as_of(as_of, now)
    output = Path(output)
    dates = a_trade_dates()
    target = pd.Timestamp(as_of)
    if target not in dates:
        raise ValueError('Requested date is not an A-share trading session')
    pos = dates.get_loc(target)
    if pos < 5 or pos+5 >= len(dates):
        raise ValueError('Trading calendar does not cover lookback and tracking expiry')
    # Include T: T-5 is retained on its fifth absent session; T-6 expires.
    pool_dates = dates[pos-5:pos+1]
    window = dates[pos-3:pos]
    output.mkdir(parents=True, exist_ok=True)
    audit = output / f'audit-{as_of}'
    audit.mkdir(exist_ok=True)
    pools, sources = {}, []
    for day in pool_dates:
        key = str(day.date())
        pools[key], metadata = fetch_limit_pool(key, audit)
        sources.append(metadata)
        print(f'pool {key}: {len(pools[key])} main-board stocks', flush=True)
    current_day = str(pool_dates[-1].date())
    members = {}
    for offset, day in enumerate(pool_dates):
        key = str(day.date())
        for ticker, item in pools[key].items():
            current = offset == 5
            remaining = None if current else offset + 1
            members[ticker] = {'ticker':ticker, 'company_name':item['n'], 'market':'A',
                'pool_date':key, 'tracking_state':'当日名单' if current else '延续跟踪',
                'remaining_sessions':remaining,
                'exit_date':None if current else str(dates[pos-5+offset+1].date()),
                'expiry_date':None if current else str(dates[pos+remaining-1].date()),
                'limit_close':item['p']/1000, 'consecutive_limits':item.get('lbc')}

    def worker(item):
        item = dict(item)
        ticker = item['ticker']
        try:
            # qdate in this endpoint can report today's service date even for
            # historical requests. Validate each membership against raw dated bars.
            raw_path = audit / f'{ticker}-raw.csv'
            if raw_path.exists():
                raw = pd.read_csv(raw_path, index_col=0, parse_dates=True)
            else:
                raw = _daily_block(('sh' if ticker.startswith('6') else 'sz')+ticker,
                                   str((pool_dates[0]-pd.Timedelta(days=7)).date()), as_of, '')
                raw.to_csv(raw_path)
            for day, pool in pools.items():
                if ticker not in pool:
                    continue
                row = raw.loc[pd.Timestamp(day)]
                if abs(float(row.Close)-pool[ticker]['p']/1000) > .011 or abs(float(row.Close)-float(row.High)) > .011:
                    raise ValueError(f'{day}: limit-up pool does not match dated raw close/high')
            price_path = audit / f'{ticker}-adjusted.csv'
            meta_path = audit / f'{ticker}-source.json'
            if price_path.exists() and meta_path.exists():
                prices = pd.read_csv(price_path, index_col=0, parse_dates=True)
                meta = json.loads(meta_path.read_text(encoding='utf-8'))
                source, note = meta['source'], meta['note']
            else:
                try:
                    prices, source, note = completed_prices(ticker, as_of)
                except Exception:
                    prices, source, note = sina_completed_prices(ticker, as_of)
                prices.to_csv(price_path)
                meta_path.write_text(json.dumps({'source':source, 'note':note}, ensure_ascii=False), encoding='utf-8')
            prices = prices.loc['2016-01-01':as_of]
            if prices.empty or prices.index[-1] != target:
                prices, source, note = sina_completed_prices(ticker, as_of)
                prices.to_csv(price_path)
                meta_path.write_text(json.dumps({'source':source,'note':note},ensure_ascii=False),encoding='utf-8')
            st = calculate_supertrend(prices)
            recent = st.loc[st.index.isin(window) & (st.event == '买入')]
            events = st[st.event == '买入']
            current = item['tracking_state'] == '当日名单'
            item.update({'data_date':as_of, 'close':float(st.iloc[-1].Close),
                'supertrend':float(st.iloc[-1].supertrend),
                'state':'持有' if st.iloc[-1].direction == 1 else '观望',
                'signal':'买入' if st.iloc[-1].event == '买入' else '', 'execution_date':str(dates[pos+1].date()),
                'last_event':events.iloc[-1].event if len(events) else '',
                'last_event_date':str(events.index[-1].date()) if len(events) else '',
                'recent_buy':'有' if len(recent) else '无', 'recent_buys':[],
                'health':'正常', 'data_source':source, 'adjustment_note':note,
                'daily_bar_count':len(prices), 'pool_price_verified':True})
            if not all(day in st.index for day in window):
                item['recent_buy'] = '数据不足'
            if current:
                for day in recent.index:
                    idx = dates.get_loc(day)
                    item['recent_buys'].append({'ticker':ticker, 'company_name':item['company_name'],
                        'pool_date':item['pool_date'], 'buy_date':str(day.date()),
                        'sessions_ago':int(pos-idx), 'original_execution_date':str(dates[idx+1].date()),
                        'state':item['state']})
            else:
                item['recent_buy'] = '—'
        except Exception as exc:
            item.update({'health':'更新失败', 'error':str(exc), 'recent_buy':'数据不足',
                         'recent_buys':[], 'signal':'', 'state':None})
        return item

    records = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        for record in executor.map(worker, members.values()):
            records.append(record)
            if len(records) % 20 == 0 or len(records) == len(members):
                print(f'calculated {len(records)}/{len(members)}; errors {sum(r["health"] != "正常" for r in records)}', flush=True)
    fresh = [r for r in records if r['health']=='正常']
    triggers = [r for r in fresh if r['signal']=='买入']
    snapshot = {'module':'st-limit', 'schema_version':2, 'mode':mode, 'only_buy':True,
        'as_of':as_of, 'pool_date':current_day, 'lookback_dates':[str(d.date()) for d in window],
        'generated_at_cn':pd.Timestamp.now(tz='Asia/Shanghai').isoformat(),
        'strategy':{'interval':'1d', 'atr_length':10, 'multiplier':3, 'carry_sessions':5},
        'coverage_note':'东方财富涨停池不含ST股票及未中断连续一字涨停的新股；接口qdate可能为服务当日，历史入池逐条用不复权收盘价及最高价核验。',
        'pool_sources':sources, 'stock_pool_count':len(records), 'current_pool_count':len(pools[current_day]),
        'success_count':len(fresh), 'failure_count':len(records)-len(fresh),
        'records':records, 'triggers':triggers,
        'recent_buys':[b for r in fresh for b in r['recent_buys']]}
    save_results(output, snapshot)
    print(json.dumps({k:v for k,v in snapshot.items() if k in ('as_of','stock_pool_count','current_pool_count','success_count','failure_count')}, ensure_ascii=True), flush=True)
    return snapshot


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', help='Optional completed date for a historical trial; omit for daily update')
    parser.add_argument('--output', type=Path, default=ROOT/'data'/'st-limit')
    args = parser.parse_args()
    snapshot = run_trial(args.as_of, args.output, mode='historical-trial' if args.as_of else 'daily')
    require_fresh_coverage([('st-板', snapshot)])
