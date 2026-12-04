"""Deterministic three-dimension ranking; no liquidity screen or price forecast."""
from __future__ import annotations

import math
import pandas as pd


def calculate_trend_metrics(prices, as_of, baseline_date, benchmark_return20):
    day, baseline = pd.Timestamp(as_of), pd.Timestamp(baseline_date)
    frame = prices.loc[:day].sort_index()
    if frame.empty or frame.index[-1] != day or len(frame) < 65:
        raise ValueError('评分需要截至行情日的至少65根完整日线')
    close = frame.Close.astype(float)
    if not frame.index.is_unique or not all(math.isfinite(x) and x > 0 for x in close):
        raise ValueError('评分收盘价存在重复、非正值或缺失')
    history = close.loc[:baseline]
    if history.empty or baseline >= day or not math.isfinite(benchmark_return20):
        raise ValueError('缺少与沪深300对齐的20交易日比较区间')
    ma20 = float(close.rolling(20).mean().iloc[-1])
    ma60_series = close.rolling(60).mean()
    ma60, previous_ma60 = float(ma60_series.iloc[-1]), float(ma60_series.iloc[-6])
    last = float(close.iloc[-1])
    own_return = (last / float(history.iloc[-1])-1)*100
    excess = own_return-benchmark_return20
    distance = (last/ma20-1)*100
    trend = 2*int(last > ma20)+3*int(ma20 > ma60)+3*int(ma60 > previous_ma60)
    strength = round(min(6., max(0., excess*6/15)), 1)
    chase = round(max(0., 6*(1-distance/15)), 1) if 0 <= distance <= 15 else 0.
    return {'status':'正常', 'scoring_version':2, 'ma20':ma20, 'ma60':ma60, 'ma60_previous5':previous_ma60,
            'stock_return20':own_return, 'benchmark_return20':benchmark_return20,
            'excess_return20':excess, 'distance_ma20_pct':distance,
            'trend_score':trend, 'relative_score':strength, 'anti_chase_score':chase,
            'total_score':round(trend+strength+chase,1), 'baseline_date':str(baseline.date()),
            'stock_baseline_date':str(history.index[-1].date())}


def build_trend_selection(records, as_of, pe_min, pe_max, benchmark):
    ranked, unavailable = [], []
    for row in records:
        try:
            pe_ok = pe_min <= float(row.get('pe_ttm')) <= pe_max
        except (TypeError, ValueError):
            pe_ok = False
        today = row.get('signal') == '买入'
        prior = row.get('tracking_state') == '当日名单' and row.get('recent_buy') == '有'
        if (row.get('health') != '正常' or row.get('data_date') != as_of or row.get('state') != '持有'
                or not pe_ok or not (today or prior)):
            continue
        candidate = {key:row.get(key) for key in ['ticker','company_name','tracking_state',
                     'pe_ttm','pe_date','consecutive_limits','volume_multiple20','volume_label']}
        candidate.update({'signal_source':'当日新买入' if today else '此前3个交易日买入',
                          'buy_date':as_of if today else row.get('last_event_date')})
        metrics = row.get('trend_metrics') or {'status':'数据不足', 'error':'等待评分数据更新'}
        candidate.update(metrics)
        if metrics.get('status') == '正常' and metrics.get('scoring_version') == 2:
            ranked.append(candidate)
        else:
            candidate.update({'rank':None,'priority':'待数据','status':'数据不足'})
            for key in ['total_score','trend_score','relative_score','anti_chase_score']:
                candidate.pop(key,None)
            if metrics.get('status') == '正常':
                candidate['error']='等待20分制评分更新'
            unavailable.append(candidate)
    ranked.sort(key=lambda r:(-r['total_score'], -r['trend_score'], -r['relative_score'],
                              abs(r['distance_ma20_pct']), -r['excess_return20'], r['ticker']))
    for rank, row in enumerate(ranked, 1):
        row.update({'rank':rank, 'priority':'优先观察' if row['total_score']>=16 else
                    ('次级观察' if row['total_score']>=12 else '低优先级')})
    return {'version':2, 'score_max':20, 'weights':{'trend':8,'relative':6,'anti_chase':6},
            'as_of':as_of, 'benchmark':benchmark,
            'candidate_count':len(ranked)+len(unavailable), 'ranked_count':len(ranked),
            'unavailable_count':len(unavailable),
            'records':ranked+sorted(unavailable,key=lambda r:r['ticker'])}
