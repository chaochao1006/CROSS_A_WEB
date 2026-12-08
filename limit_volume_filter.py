"""Completed-day volume confirmation for the same-day limit-up/ST entry."""
import math
import pandas as pd

MIN_VOLUME_MULTIPLE = 2.5
VOLUME_RULE = 'same-day-limit-st-buy-volume20-ge2p5-v1'


def volume_confirmation(prices, as_of):
    frame = prices.loc[:pd.Timestamp(as_of)].sort_index()
    unavailable = {'volume_status':'数据不足', 'volume_pass':False,
                   'volume_today':None, 'volume_mean20_prior':None,
                   'volume_multiple20':None, 'volume_label':'数据不足'}
    if len(frame) < 21 or frame.index[-1] != pd.Timestamp(as_of) or not frame.index.is_unique:
        return unavailable
    values = pd.to_numeric(frame['Volume'].iloc[-21:], errors='coerce')
    if not all(math.isfinite(x) and x > 0 for x in values):
        return unavailable
    today, average = float(values.iloc[-1]), float(values.iloc[:-1].mean())
    multiple = today / average
    label = ('极端爆量' if multiple >= 5 else '爆量' if multiple >= 4 else
             '大幅放量' if multiple >= 3 else '明显放量' if multiple >= MIN_VOLUME_MULTIPLE else '未达2.5倍')
    return {'volume_status':'正常', 'volume_pass':multiple >= MIN_VOLUME_MULTIPLE,
            'volume_today':today, 'volume_mean20_prior':average,
            'volume_multiple20':multiple, 'volume_label':label}


def qualifies_entry(row, as_of):
    return (row.get('health') == '正常' and row.get('data_date') == as_of
            and row.get('pool_date') == as_of and row.get('tracking_state') == '当日名单'
            and row.get('signal') == '买入' and row.get('pool_price_verified') is True
            and row.get('volume_pass') is True
            and (row.get('volume_multiple20') or 0) >= MIN_VOLUME_MULTIPLE)
