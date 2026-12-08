"""Daily same-close limit-up watchlist with buy-only Supertrend alerts."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import hashlib
import math
from pathlib import Path
import time

import akshare as ak
import pandas as pd
import requests

from market_data_fallback import _daily_block
from super_trend_core import a_trade_dates, completed_prices, calculate_supertrend, session_context, normalize, validate_daily, ROOT
from run_monitor import save_json, require_fresh_coverage
from trend_selection import calculate_trend_metrics, build_trend_selection
from closed_daily_completion import complete_sina_hfq_session
from limit_volume_filter import MIN_VOLUME_MULTIPLE, VOLUME_RULE, volume_confirmation, qualifies_entry

PE_MIN, PE_MAX = 10.0, 100.0
SELECTION_RULE = 'entry-pe-ttm-10-to100-' + VOLUME_RULE


def pe_in_range(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and PE_MIN <= number <= PE_MAX


def fetch_pe_history(tickers, start, end, audit):
    """Fetch dated PE-TTM, including negative values; never substitute today's PE."""
    codes = sorted(set(tickers))
    digest = hashlib.sha256(','.join(codes).encode()).hexdigest()[:12]
    path = audit / f'pe-ttm-{start}-{end}-{digest}.json'
    if path.exists():
        rows = json.loads(path.read_text(encoding='utf-8'))['records']
    else:
        rows = []
        for offset in range(0, len(codes), 100):
            batch = codes[offset:offset+100]
            symbols = ','.join(f'"{code}"' for code in batch)
            filters = f'(SECURITY_CODE in ({symbols}))(TRADE_DATE>=\'{start}\')(TRADE_DATE<=\'{end}\')'
            page, pages, received = 1, 1, []
            expected_count = None
            while page <= pages:
                params = {'reportName':'RPT_VALUEANALYSIS_DET',
                    'columns':'SECURITY_CODE,TRADE_DATE,PE_TTM,CLOSE_PRICE', 'filter':filters,
                    'pageSize':5000, 'pageNumber':page, 'sortColumns':'TRADE_DATE,SECURITY_CODE',
                    'sortTypes':'-1,1', 'source':'WEB', 'client':'WEB'}
                for attempt in range(3):
                    try:
                        response = requests.get('https://datacenter-web.eastmoney.com/api/data/v1/get',
                                                params=params, timeout=25)
                        response.raise_for_status()
                        payload = response.json()
                        result = payload.get('result')
                        if not payload.get('success') or not isinstance(result, dict):
                            raise ValueError('Dated PE-TTM service unavailable')
                        pages = int(result['pages'])
                        expected_count = int(result['count'])
                        received.extend(result.get('data') or [])
                        break
                    except (requests.RequestException, ValueError, KeyError, TypeError):
                        if attempt == 2:
                            raise
                        time.sleep(1)
                page += 1
            if len(received) != expected_count:
                raise ValueError('Incomplete PE-TTM response')
            rows.extend(received)
        save_json(path, {'source':'东方财富 RPT_VALUEANALYSIS_DET / PE_TTM',
                         'start':start, 'end':end, 'records':rows})
    lookup = {}
    for row in rows:
        code, day = row['SECURITY_CODE'], str(row['TRADE_DATE'])[:10]
        if code not in codes or not start <= day <= end or (code, day) in lookup:
            raise ValueError('Unexpected date, stock or duplicate in PE-TTM response')
        lookup[(code, day)] = row
    return lookup


def filter_pool_by_pe(pool, day, valuations):
    kept, excluded, missing = {}, 0, 0
    for ticker, item in pool.items():
        row = valuations.get((ticker, day))
        try:
            pe = float(row['PE_TTM'])
            close = float(row['CLOSE_PRICE'])
            valid = math.isfinite(pe) and math.isfinite(close) and abs(close-item['p']/1000) <= .011
        except (KeyError, TypeError, ValueError):
            valid = False
        if not valid:
            missing += 1
        elif not pe_in_range(pe):
            excluded += 1
        else:
            kept[ticker] = {**item, 'pe_ttm':pe, 'pe_date':day}
    return kept, {'pe_pass_count':len(kept), 'pe_excluded_count':excluded, 'pe_missing_count':missing}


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


def fetch_limit_pool(day, audit_dir, archive_dir=None):
    path = audit_dir / f'limit-up-{day}.json'
    payload = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding='utf-8'))
            validate_limit_pool(cached)
            payload = cached
        except (OSError, ValueError, KeyError, TypeError):
            pass  # Never silently deduplicate an incomplete cached response.
    if payload is None and archive_dir is not None:
        archive_path = Path(archive_dir) / f'{day}.json'
        try:
            saved = json.loads(archive_path.read_text(encoding='utf-8'))
            if not isinstance(saved, dict) or saved.get('requested_date') != day:
                raise ValueError('Archived pool date does not match requested date')
            validate_limit_pool(saved['payload'])
            payload = saved['payload']
            save_json(path, payload)
        except (OSError, ValueError, KeyError, TypeError):
            pass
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
    if archive_dir is not None:
        save_json(Path(archive_dir) / f'{day}.json', {'requested_date':day,'payload':payload})
    # Positive allow-list excludes STAR, ChiNext and Beijing securities.
    main = {r['c']:r for r in rows if r['c'].startswith(('000','001','002','003','600','601','603','605'))}
    return main, {'requested_date':day, 'response_qdate':payload['data'].get('qdate'),
                  'source_count':len(rows), 'source_unique_count':len(rows),
                  'count_verified':True, 'main_board_count':len(main)}


def supplement_sina_completed_session(prices, ticker, expected):
    now = pd.Timestamp.now(tz='Asia/Shanghai')
    if expected != now.date().isoformat() or now.hour*60+now.minute < 15*60+15:
        raise ValueError('Sina also lacks the target completed session; live supplementation is not available')
    dates = a_trade_dates()
    position = dates.get_loc(pd.Timestamp(expected))
    previous = str(dates[position-1].date())
    if prices.empty or prices.index[-1] != pd.Timestamp(previous):
        raise ValueError('Sina history is missing more than one market session')
    symbol = ('sh' if ticker.startswith('6') else 'sz')+ticker
    raw = _daily_block(symbol,previous,expected,'')
    validate_daily(raw)
    factors = ak.stock_zh_a_daily(symbol=symbol,adjust='hfq-factor')
    response = requests.get('https://qt.gtimg.cn/q='+symbol,timeout=20)
    response.raise_for_status()
    fields = response.text.split('"')[1].split('~')
    if len(fields)<35 or fields[2] != ticker:
        raise ValueError('Unexpected Tencent closing quote')
    quote = {'time':fields[30],'Close':float(fields[3]),'previous_close':float(fields[4]),
             'Open':float(fields[5]),'High':float(fields[33]),'Low':float(fields[34])}
    prices = complete_sina_hfq_session(prices,raw,factors,quote,expected,previous)
    return prices, raw.loc[[pd.Timestamp(expected)]]


def sina_completed_prices(ticker, expected):
    """Use complete adjusted history when the usual adjusted feed lags."""
    symbol = ('sh' if ticker.startswith('6') else 'sz')+ticker
    params = {'symbol':symbol, 'start_date':'20160101', 'end_date':expected.replace('-', '')}
    prices = normalize(ak.stock_zh_a_daily(**params, adjust='hfq'), expected)
    validate_daily(prices)
    supplemented = prices.index[-1] != pd.Timestamp(expected)
    if supplemented:
        prices,raw = supplement_sina_completed_session(prices,ticker,expected)
    else:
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
    source = '新浪财经 daily hfq（完整历史）'
    note = '后复权全历史归一至目标日原始收盘价；不拼接不同复权口径的单根K线'
    if supplemented:
        source += ' + 经收盘报价及新浪历史因子核验的末日日线'
        note += '；仅补一个已收盘交易日，同时核对OHLC、重叠日复权价格及除权参考昨收'
    return prices, source, note


def resolve_as_of(as_of=None, now=None):
    closed, _ = session_context('A', now)
    if as_of is not None and pd.Timestamp(as_of) > pd.Timestamp(closed):
        raise ValueError('Requested date is not a completed A-share session')
    return as_of or closed


def load_trend_benchmark(expected, baseline_date, audit):
    path = audit / 'benchmark-csi300.csv'
    if path.exists():
        prices = pd.read_csv(path, index_col=0, parse_dates=True)
    else:
        prices = _daily_block('sh000300', baseline_date, expected, '')
    prices = prices.loc[baseline_date:expected]
    validate_daily(prices)
    if pd.Timestamp(expected) not in prices.index or pd.Timestamp(baseline_date) not in prices.index:
        raise ValueError('沪深300日线未覆盖共同的20交易日区间')
    prices.to_csv(path)
    result = (float(prices.loc[expected].Close)/float(prices.loc[baseline_date].Close)-1)*100
    return {'name':'沪深300','symbol':'000300','source':'腾讯证券指数不复权日线',
            'as_of':expected,'baseline_date':baseline_date,'return20':result,'status':'正常'}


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
    try:
        if pos < 20:
            raise ValueError('交易日历不足20个交易日')
        benchmark = load_trend_benchmark(as_of, str(dates[pos-20].date()), audit)
    except Exception as exc:
        benchmark = {'name':'沪深300','as_of':as_of,'status':'数据不足','error':str(exc)}
    pools, sources = {}, []
    for day in pool_dates:
        key = str(day.date())
        pools[key], metadata = fetch_limit_pool(key, audit, archive_dir=output/'pools')
        sources.append(metadata)
        print(f'pool {key}: {len(pools[key])} main-board stocks', flush=True)
    current_day = str(pool_dates[-1].date())
    raw_current_count = len(pools[current_day])
    valuations = fetch_pe_history({ticker for pool in pools.values() for ticker in pool},
                                  str(pool_dates[0].date()), as_of, audit)
    for metadata in sources:
        day = metadata['requested_date']
        metadata.setdefault('main_board_count', len(pools[day]))
        pools[day], summary = filter_pool_by_pe(pools[day], day, valuations)
        metadata.update(summary)
        print(f'PE filter {day}: {summary}', flush=True)
    if sum(s['main_board_count']-s['pe_missing_count'] for s in sources) == 0:
        raise ValueError('No valid dated PE-TTM observations; cannot treat data failure as an empty pool')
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
                'limit_close':item['p']/1000, 'consecutive_limits':item.get('lbc'),
                'pe_ttm':item['pe_ttm'], 'pe_date':item['pe_date'], 'selection_rule':SELECTION_RULE}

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
            item.update(volume_confirmation(prices, as_of))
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
                        'pe_ttm':item['pe_ttm'], 'pe_date':item['pe_date'],
                        'sessions_ago':int(pos-idx), 'original_execution_date':str(dates[idx+1].date()),
                        'state':item['state']})
            else:
                item['recent_buy'] = '—'
            try:
                if benchmark['status'] != '正常':
                    raise ValueError(benchmark['error'])
                item['trend_metrics'] = calculate_trend_metrics(prices, as_of,
                    benchmark['baseline_date'], benchmark['return20'])
            except Exception as exc:
                item['trend_metrics'] = {'status':'数据不足','error':str(exc)}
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
    triggers = [r for r in fresh if qualifies_entry(r, as_of)]
    snapshot = {'module':'st-limit', 'schema_version':2, 'mode':mode, 'only_buy':True,
        'as_of':as_of, 'pool_date':current_day, 'lookback_dates':[str(d.date()) for d in window],
        'selection_rule':SELECTION_RULE,
        'volume_filter':{'version':1, 'rule':VOLUME_RULE, 'lookback':20,
                        'min_multiple':MIN_VOLUME_MULTIPLE, 'exclude_today':True, 'same_day_only':True,
                        'bands':{'明显放量':'2.5≤倍数<3','大幅放量':'3≤倍数<4',
                                 '爆量':'4≤倍数<5','极端爆量':'倍数≥5'}},
        'pe_filter':{'field':'PE_TTM', 'min':PE_MIN, 'max':PE_MAX, 'inclusive':True,
                     'date_basis':'涨停入池日', 'source':'东方财富 RPT_VALUEANALYSIS_DET'},
        'raw_current_pool_count':raw_current_count,
        'generated_at_cn':pd.Timestamp.now(tz='Asia/Shanghai').isoformat(),
        'strategy':{'interval':'1d', 'atr_length':10, 'multiplier':3, 'carry_sessions':5},
        'coverage_note':'东方财富涨停池不含ST股票及未中断连续一字涨停的新股；接口qdate可能为服务当日，历史入池逐条用不复权收盘价及最高价核验。',
        'pool_sources':sources, 'stock_pool_count':len(records), 'current_pool_count':len(pools[current_day]),
        'success_count':len(fresh), 'failure_count':len(records)-len(fresh),
        'records':records, 'triggers':triggers,
        'recent_buys':[b for r in fresh for b in r['recent_buys']]}
    snapshot['trend_selection'] = build_trend_selection(triggers, as_of, PE_MIN, PE_MAX, benchmark)
    save_results(output, snapshot)
    print(json.dumps({k:v for k,v in snapshot.items() if k in ('as_of','stock_pool_count','current_pool_count','success_count','failure_count')}, ensure_ascii=True), flush=True)
    return snapshot


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', help='Optional completed date for a historical trial; omit for daily update')
    parser.add_argument('--output', type=Path, default=ROOT/'data'/'st-limit')
    args = parser.parse_args()
    snapshot = run_trial(args.as_of, args.output, mode='historical-trial' if args.as_of else 'daily')
    if snapshot['stock_pool_count']:
        require_fresh_coverage([('st-板', snapshot)])
    else:
        print('st-板: no stocks passed the PE-TTM selection rule', flush=True)
