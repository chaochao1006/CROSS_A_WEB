"""Closed daily bars: low consolidation followed by an unusual volume day."""
import math
import re

import numpy as np
import pandas as pd

RULES = {
    'pe_min': -200, 'pe_max': 200, 'market_cap_max_yuan': 80_000_000_000, 'volume_min': 3,
    'low_lookback': 250, 'low_position_max': .35,
    'box_lookback': 40, 'box_amplitude_max': .25,
    'ma20_change_sessions': 10, 'ma20_change_abs_max': .035,
    'breakout_close_position_min': .70, 'change_min_exclusive': .05,
}
ALLOWED_CATEGORIES = ('放量突破', '低位放量异动')


def is_mainboard(code):
    return bool(re.fullmatch(r'(?:600|601|603|605|000|001|002|003)\d{3}', str(code)))


def valid_pe(value):
    try:
        number = float(value)
        return math.isfinite(number) and RULES['pe_min'] <= number <= RULES['pe_max']
    except (TypeError, ValueError):
        return False


def volume_label(ratio):
    return '极端爆量' if ratio >= 5 else '爆量' if ratio >= 4 else '大幅放量'


def valid_market_cap(value):
    try:
        number = float(value)
        return math.isfinite(number) and 0 < number < RULES['market_cap_max_yuan']
    except (TypeError, ValueError):
        return False


def prepare_bars(frame, day, previous_session):
    """Reject stale, resumed, zero-volume or insufficient history explicitly."""
    df = frame.loc[:day].copy()
    if not df.index.is_monotonic_increasing or not df.index.is_unique:
        raise ValueError('日线日期重复或未排序')
    if len(df) < 251:
        return None, '历史不足251根日线'
    if df.index[-1] != pd.Timestamp(day):
        return None, '停牌/行情未更新至目标日'
    if df.index[-2] != pd.Timestamp(previous_session):
        return None, '复牌首日/前一交易日日线缺失'
    values = df[['Open', 'High', 'Low', 'Close', 'Volume']].iloc[-251:]
    if (not np.isfinite(values.to_numpy(dtype=float)).all()
            or (values[['Open', 'High', 'Low', 'Close']] <= 0).any().any()
            or (values.Volume.iloc[-21:] <= 0).any()):
        return None, '价格或成交量缺失/非正数'
    if ((values.High < values[['Open', 'Close', 'Low']].max(axis=1)) |
            (values.Low > values[['Open', 'Close', 'High']].min(axis=1))).any():
        raise ValueError('日线高低开收不一致')
    return df, None


def volume_ratio(frame):
    return float(frame.Volume.iloc[-1] / frame.Volume.iloc[-21:-1].mean())


def evaluate(frame, day, previous_session, *, require_low=True):
    df, reason = prepare_bars(frame, day, previous_session)
    if reason:
        return None, reason
    ratio = volume_ratio(df)
    if ratio < RULES['volume_min']:
        return None, '放量不足3倍'
    prior, today = df.iloc[:-1], df.iloc[-1]
    low, high = float(prior.Low.iloc[-250:].min()), float(prior.High.iloc[-250:].max())
    if high <= low:
        return None, '250日价格区间无效'
    position = float((prior.Close.iloc[-1] - low) / (high - low))
    box_low, box_high = float(prior.Low.iloc[-40:].min()), float(prior.High.iloc[-40:].max())
    amplitude = box_high / box_low - 1
    ma = prior.Close.rolling(20).mean()
    slope = float(ma.iloc[-1] / ma.iloc[-11] - 1)
    if require_low and position > RULES['low_position_max']:
        return None, '不在250日低位区域'
    if amplitude > RULES['box_amplitude_max']:
        return None, '此前40日振幅超过25%'
    if abs(slope) > RULES['ma20_change_abs_max']:
        return None, 'MA20近10日变化超过±3.5%'
    change = float(today.Close / prior.Close.iloc[-1] - 1)
    close_position = float((today.Close-today.Low)/(today.High-today.Low)) if today.High > today.Low else 1.0
    if round(change, 12) <= RULES['change_min_exclusive']:
        return None, '当日涨幅未超过5%'
    if today.Close < box_low:
        return None, '放量转弱，已排除'
    elif today.Close > box_high and close_position >= RULES['breakout_close_position_min']:
        category = '放量突破'
    else:
        category = '低位放量异动'
    return {
        'data_date': day, 'category': category, 'close': float(today.Close),
        'change_pct': change*100, 'volume': float(today.Volume),
        'average_volume20': float(prior.Volume.iloc[-20:].mean()),
        'volume_multiple20': ratio, 'volume_label': volume_label(ratio),
        'low_position_pct': position*100, 'box_amplitude_pct': amplitude*100,
        'ma20_change10_pct': slope*100, 'box_high': box_high, 'box_low': box_low,
        'close_position_pct': close_position*100,
    }, None


def rank_records(records):
    priority = {'放量突破': 0, '低位放量异动': 1}
    ordered = sorted((r for r in records if r.get('category') in ALLOWED_CATEGORIES), key=lambda r: (priority[r['category']], -r['volume_multiple20'],
                                            -r['close_position_pct'], r['ticker']))
    return [{**row, 'rank': i+1} for i, row in enumerate(ordered)]
