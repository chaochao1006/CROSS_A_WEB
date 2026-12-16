"""Daily full-mainboard scanner. Run with --as-of YYYY-MM-DD for a dated preview."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import argparse
import inspect
from io import BytesIO
import json
import math
from pathlib import Path
from zipfile import BadZipFile
import threading
import time

import akshare as ak
import pandas as pd
import requests

from bottom_volume_core import RULES, ALLOWED_CATEGORIES, is_mainboard, valid_pe, valid_market_cap, prepare_bars, volume_ratio, evaluate, rank_records
from super_trend_core import a_trade_dates, session_context
from run_monitor import DATA_DIR, save_json

MODULE = 'bottom-volume'
_decoder = None
_decode_lock = threading.Lock()
_local = threading.local()


def request(url, **kwargs):
    if not hasattr(_local, 'session'):
        _local.session = requests.Session()
        _local.session.headers['User-Agent'] = 'Mozilla/5.0'
    for attempt in range(3):
        try:
            response = _local.session.get(url, timeout=(10, 25), **kwargs)
            response.raise_for_status()
            response.encoding = 'utf-8'
            return response
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(attempt+1)


def dated_valuations(day, audit):
    path = audit / f'valuations-cap-{day}.json'
    if path.exists():
        rows = json.loads(path.read_text(encoding='utf-8'))
    else:
        rows, page, pages, count = [], 1, 1, 0
        while page <= pages:
            params = {'reportName': 'RPT_VALUEANALYSIS_DET',
                      'columns': 'SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,PE_TTM,CLOSE_PRICE,TOTAL_MARKET_CAP',
                      'filter': f"(TRADE_DATE='{day}')", 'pageSize': 5000, 'pageNumber': page,
                      'sortColumns': 'SECURITY_CODE', 'sortTypes': '1', 'source': 'WEB', 'client': 'WEB'}
            payload = request('https://datacenter-web.eastmoney.com/api/data/v1/get', params=params).json()
            result = payload.get('result')
            if not payload.get('success') or not result:
                raise ValueError(f'{day} PE-TTM数据尚未发布或源不可用')
            pages, count = int(result['pages']), int(result['count'])
            rows.extend(result.get('data') or [])
            page += 1
        if len(rows) != count or len(rows) < 4000:
            raise ValueError('PE-TTM全市场分页数据不完整')
        save_json(path, rows)
    lookup = {}
    for row in rows:
        code = row['SECURITY_CODE']
        if code in lookup or str(row['TRADE_DATE'])[:10] != day:
            raise ValueError('PE-TTM出现重复股票或日期不符')
        lookup[code] = row
    return lookup


def exchange_mainboard_master(day):
    """Bounded, retried requests; AKShare's SSE helper has no request timeout."""
    sh_payload = request('https://query.sse.com.cn/sseQuery/commonQuery.do',
        headers={'Referer': 'https://www.sse.com.cn/assortment/stock/list/share/'},
        params={'STOCK_TYPE': '1', 'sqlId': 'COMMON_SSE_CP_GPJCTPZ_GPLB_GP_L',
                'COMPANY_STATUS': '2,4,5,7,8', 'type': 'inParams', 'isPagination': 'true',
                'pageHelp.pageSize': '10000', 'pageHelp.pageNo': '1'}).json()
    sh = pd.DataFrame(sh_payload['result']).rename(columns={
        'A_STOCK_CODE': '证券代码', 'SEC_NAME_CN': '证券简称', 'LIST_DATE': '上市日期'})
    response = request('https://www.szse.cn/api/report/ShowReport',
        params={'SHOWTYPE': 'xlsx', 'CATALOGID': '1110', 'TABKEY': 'tab1'})
    sz = pd.read_excel(BytesIO(response.content), dtype={'A股代码': str})
    pool = {}
    for df, code_col, name_col, listing_col in [
        (sh, '证券代码', '证券简称', '上市日期'),
        (sz, 'A股代码', 'A股简称', 'A股上市日期')]:
        for row in df.to_dict('records'):
            code = str(row[code_col]).split('.')[0].zfill(6)
            listed = pd.to_datetime(row[listing_col], errors='coerce')
            if is_mainboard(code) and pd.notna(listed) and listed.normalize() <= pd.Timestamp(day):
                pool[code] = str(row[name_col])
    return pool


def validate_mainboard_master(pool, day):
    if len(pool) < 2800 or any(not is_mainboard(c) or not n or str(n) == 'nan' for c, n in pool.items()):
        raise ValueError('沪深主板证券名单异常或不完整')
    # A fallback must not silently shrink the universe after a partial upstream response.
    for module in ('bottom-volume', 'sideways-volume'):
        path = DATA_DIR/module/'latest.json'
        if not path.exists():
            continue
        previous = json.loads(path.read_text(encoding='utf-8'))
        if previous.get('data_date') and previous.get('master_count'):
            age = (pd.Timestamp(day)-pd.Timestamp(previous['data_date'])).days
            if 0 <= age <= 31 and len(pool) < previous['master_count']*.99:
                raise ValueError('主板证券名单较最近完整扫描减少超过1%，拒绝当作完整股票池')


def mainboard_master(day, audit):
    path = audit / f'master-{day}.json'
    if path.exists():
        pool = json.loads(path.read_text(encoding='utf-8'))
        validate_mainboard_master(pool, day)
        return pool
    try:
        pool = exchange_mainboard_master(day)
        validate_mainboard_master(pool, day)
        source = {'source': '沪深交易所证券名单', 'fallback': False}
    except (requests.RequestException, ValueError, KeyError, TypeError, BadZipFile) as exc:
        # This is the full dated valuation snapshot, before any PE/cap/ST screening.
        # Missing PE remains missing and will be disclosed by the normal PE filter.
        values = dated_valuations(day, audit)
        pool = {code: str(row['SECURITY_NAME_ABBR']) for code, row in values.items() if is_mainboard(code)}
        validate_mainboard_master(pool, day)
        source = {'source': '东方财富同日全市场估值证券名单（按主板代码筛选）', 'fallback': True,
                  'primary_error': str(exc)[:500]}
        print(f'交易所名单获取失败，改用{day}完整估值证券名单：{len(pool)}只', flush=True)
    save_json(audit/f'master-source-{day}.json', {'data_date': day, 'master_count': len(pool), **source})
    save_json(path, pool)
    return pool


def init_decoder():
    global _decoder
    if _decoder is None:
        source = inspect.getmodule(ak.stock_zh_a_daily)
        _decoder = source.py_mini_racer.MiniRacer()
        _decoder.eval(source.hk_js_decode)


def raw_daily(code, day, audit):
    path = audit / day / f'{code}.json'
    if path.exists():
        rows = json.loads(path.read_text(encoding='utf-8'))
    else:
        symbol = ('sh' if code.startswith('6') else 'sz') + code
        encoded = request(f'https://finance.sina.com.cn/realstock/company/{symbol}/hisdata_klc2/klc_kl.js').text
        encoded = encoded.split('=', 1)[1].split(';', 1)[0].replace('"', '').strip()
        with _decode_lock:
            rows = _decoder.call('d', encoded)
        if not isinstance(rows, list) or not rows:
            raise ValueError('新浪日线返回空数据')
        # Keep enough real trading bars; do not create or forward-fill suspension bars.
        rows = [{k: r[k] for k in ('date', 'open', 'high', 'low', 'close', 'volume')}
                for r in rows if str(r['date'])[:10] <= day][-400:]
        if rows and str(rows[-1]['date'])[:10] == day:
            save_json(path, rows)
    df = pd.DataFrame(rows).rename(columns={c: c.title() for c in ('open', 'high', 'low', 'close', 'volume')})
    if df.empty:
        raise ValueError('目标日之前无日线')
    df.index = pd.to_datetime(df.pop('date'), utc=True).dt.tz_convert(None).dt.normalize()
    return df.astype(float)


def adjusted_daily(df, code, day, audit):
    symbol = ('sh' if code.startswith('6') else 'sz') + code
    path = audit / day / f'{code}-hfq.json'
    if path.exists():
        payload = json.loads(path.read_text(encoding='utf-8'))
    else:
        text = request(f'https://finance.sina.com.cn/realstock/company/{symbol}/hfq.js').text
        payload = json.JSONDecoder().raw_decode(text.split('=', 1)[1].lstrip())[0]
        save_json(path, payload)
    rows = payload.get('data', [])
    factors = pd.Series({pd.Timestamp(r['d']): float(r['f']) for r in rows
                         if str(r['d']) <= day}, dtype=float).sort_index()
    if factors.empty or not factors.index.is_unique or (factors <= 0).any() or not all(map(math.isfinite, factors)):
        raise ValueError('复权因子缺失或无效')
    dates = df.index.union(factors.index).sort_values()
    series = factors.reindex(dates).ffill().reindex(df.index)
    if series.isna().any():
        raise ValueError('复权因子未覆盖历史日线')
    result = df.copy()
    scale = series/series.iloc[-1]
    for column in ['Open', 'High', 'Low', 'Close']:
        result[column] *= scale
    return result


def run(as_of=None, output=None, workers=8, *, require_low=True):
    module = MODULE if require_low else 'sideways-volume'
    day = as_of or session_context('A')[0]
    calendar = a_trade_dates()
    stamp = pd.Timestamp(day)
    if stamp not in calendar or stamp > pd.Timestamp(session_context('A')[0]):
        raise ValueError('只能扫描已收盘的A股交易日')
    previous = calendar[calendar.get_loc(stamp)-1].date().isoformat()
    output = Path(output or DATA_DIR/module)
    # Both modules use the identical universe and dated sources; reuse the same cache.
    audit = output/'audit' if require_low else DATA_DIR/MODULE/'audit'
    audit.mkdir(parents=True, exist_ok=True)
    master = mainboard_master(day, audit)
    valuations = dated_valuations(day, audit)
    source_path = audit/f'master-source-{day}.json'
    master_source = (json.loads(source_path.read_text(encoding='utf-8')) if source_path.exists()
                     else {'source': '沪深交易所证券名单（同日缓存）', 'fallback': False})
    eligible, missing_pe, missing_cap, rejected_pe, rejected_cap, st_count = [], [], [], 0, 0, 0
    for code, name in sorted(master.items()):
        row = valuations.get(code)
        dated_name = str(row.get('SECURITY_NAME_ABBR', name)) if row else name
        if 'ST' in name.upper() or 'ST' in dated_name.upper():
            st_count += 1
            continue
        if not row or row.get('PE_TTM') is None:
            missing_pe.append({'ticker': code, 'company_name': name, 'reason': '目标日PE-TTM缺失'})
        elif not valid_pe(row['PE_TTM']):
            rejected_pe += 1
        elif not valid_market_cap(row.get('TOTAL_MARKET_CAP')):
            try:
                cap = float(row['TOTAL_MARKET_CAP'])
                available = math.isfinite(cap) and cap > 0
            except (KeyError, TypeError, ValueError):
                available = False
            if available:
                rejected_cap += 1
            else:
                missing_cap.append({'ticker': code, 'company_name': name, 'reason': '目标日总市值缺失/无效'})
        else:
            eligible.append({'ticker': code, 'company_name': name, 'pe_ttm': float(row['PE_TTM']),
                             'pe_date': day, 'valuation_close': row['CLOSE_PRICE'],
                             'total_market_cap': float(row['TOTAL_MARKET_CAP']),
                             'market_cap_yi': float(row['TOTAL_MARKET_CAP'])/1e8, 'market_cap_date': day})
    save_json(output/'universe.json', {'data_date': day, 'source': master_source['source']+'＋东方财富当日PE_TTM及TOTAL_MARKET_CAP（元）',
                                     'master_source': master_source,
                                     'rules': RULES, 'low_filter_enabled': require_low,
                                     'mainboard_count': len(master), 'records': eligible,
                                     'missing_pe': missing_pe, 'missing_market_cap': missing_cap})
    print(f'{day}: 主板{len(master)}，剔除ST{st_count}，PE不符{rejected_pe}，PE缺失{len(missing_pe)}，'
          f'市值不符{rejected_cap}，市值缺失{len(missing_cap)}，待扫描{len(eligible)}', flush=True)
    init_decoder()  # One V8 context, initialized before threads; decoding is serialized.
    exclusions, errors, signals = Counter(), [], []

    def scan(item):
        try:
            raw = raw_daily(item['ticker'], day, audit)
            df, reason = prepare_bars(raw, day, previous)
            if reason:
                return None, reason, None
            expected_close = float(item['valuation_close'])
            if not math.isfinite(expected_close) or abs(float(df.Close.iloc[-1])-expected_close) > .011:
                raise ValueError('新浪收盘价与东方财富同日原始收盘价不一致')
            if volume_ratio(df) < RULES['volume_min']:
                return None, '放量不足3倍', None
            df = adjusted_daily(df, item['ticker'], day, audit)
            result, reason = evaluate(df, day, previous, require_low=require_low)
            return ({**item, **result} if result else None), reason, None
        except Exception as exc:
            return None, None, {'ticker': item['ticker'], 'company_name': item['company_name'], 'error': str(exc)[:400]}

    with ThreadPoolExecutor(max_workers=workers) as executor:
        tasks = [executor.submit(scan, item) for item in eligible]
        for i, task in enumerate(as_completed(tasks), 1):
            result, reason, error = task.result()
            if error:
                errors.append(error)
            elif result:
                signals.append(result)
            else:
                exclusions[reason] += 1
            if i % 100 == 0 or i == len(tasks):
                print(f'进度 {i}/{len(tasks)}：入选{len(signals)}，数据失败{len(errors)}', flush=True)
    signals = rank_records(signals)
    snapshot = {'module': module, 'schema_version': 1, 'data_interval': '1d', 'data_date': day,
                'low_filter_enabled': require_low,
                'previous_session': previous, 'run_time_cn': pd.Timestamp.now(tz='Asia/Shanghai').isoformat(),
                'rules': RULES, 'master_count': len(master), 'excluded_st_count': st_count,
                'master_source': master_source,
                'excluded_pe_count': rejected_pe, 'missing_pe_count': len(missing_pe),
                'excluded_market_cap_count': rejected_cap, 'missing_market_cap_count': len(missing_cap),
                'stock_pool_count': len(eligible), 'evaluated_count': len(eligible)-len(errors),
                'failure_count': len(errors), 'exclusion_counts': dict(exclusions),
                'category_counts': dict(Counter(r['category'] for r in signals)),
                'records': signals, 'failures': errors,
                'coverage_note': 'PE-TTM与总市值均使用目标日数据；总市值以元计，严格小于800亿元；ST按证券源名称剔除；不足251根日线及停牌/复牌首日不入选。',
                'price_note': '新浪真实日线与后复权因子，统一归一至目标日原始报价；成交量不复权。'}
    old_path = output/'history.json'
    old = json.loads(old_path.read_text(encoding='utf-8')) if old_path.exists() else {}
    history = [r for r in old.get('records', []) if r.get('data_date') != day and r.get('category') in ALLOWED_CATEGORIES]
    history.extend(signals)
    save_json(old_path, {'module': module, 'schema_version': 1, 'records': sorted(history, key=lambda r: (r['data_date'], -r['rank']), reverse=True)})
    save_json(output/'latest.json', snapshot)
    print(json.dumps({k: snapshot[k] for k in ['data_date', 'stock_pool_count', 'evaluated_count', 'failure_count', 'category_counts', 'exclusion_counts']}, ensure_ascii=False), flush=True)
    # Persist truthful partial data, but fail the job when coverage is materially incomplete.
    if not eligible or len(errors)/len(eligible) > .05 or (len(missing_pe)+len(missing_cap))/len(master) > .05:
        raise RuntimeError(f'{module}扫描覆盖不足95%，结果已标注实际失败，不能视作全市场完整结果')
    return snapshot


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--as-of')
    parser.add_argument('--output')
    parser.add_argument('--workers', type=int, default=8)
    args = parser.parse_args()
    run(args.as_of, args.output, args.workers)
