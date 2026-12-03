"""Verify a completed raw bar against quotes and dated adjustment factors."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import math

import pandas as pd


def complete_sina_hfq_session(history, raw, factors, quote, expected, previous):
    target, previous = pd.Timestamp(expected), pd.Timestamp(previous)
    if history.empty or history.index[-1] != previous or target in history.index:
        raise ValueError('Only one missing completed session can be supplemented')
    if target not in raw.index or previous not in raw.index:
        raise ValueError('Missing dated raw bars for adjustment verification')
    stamp = pd.to_datetime(quote['time'], format='%Y%m%d%H%M%S')
    if stamp.normalize() != target or stamp < target+pd.Timedelta(hours=15):
        raise ValueError('Quote is not from the target session after the close')
    columns = ['Open','High','Low','Close']
    for column in columns:
        value, official = float(raw.loc[target,column]), float(quote[column])
        if not math.isfinite(value) or value <= 0 or not math.isfinite(official) or abs(value-official)>.011:
            raise ValueError('Raw daily OHLC does not match the official closing quote')
    factor = factors.copy()
    factor.index = pd.to_datetime(factor['date']).dt.normalize()
    factor = factor.loc[factor.index<=target].sort_index()
    values = pd.to_numeric(factor['hfq_factor'], errors='raise')
    if not values.index.is_unique or not len(values) or not all(math.isfinite(v) and v>0 for v in values):
        raise ValueError('Invalid or ambiguous historical adjustment factors')
    before = values.loc[:previous]
    if before.empty:
        raise ValueError('Missing adjustment factor on the overlap date')
    previous_factor, today_factor = float(before.iloc[-1]), float(values.iloc[-1])
    for column in columns:
        adjusted = round(float(raw.loc[previous,column])*previous_factor,2)
        if abs(adjusted-float(history.iloc[-1][column]))>.011:
            raise ValueError('Historical OHLC is inconsistent with the Sina adjustment factor')
    # Ex-rights reference close verifies that a new corporate-action factor
    # has not been missed. Never infer an adjustment from today's price move.
    reference = float(raw.loc[previous,'Close'])*previous_factor/today_factor
    reference = float(Decimal(str(reference)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
    if not math.isfinite(float(quote['previous_close'])) or abs(reference-float(quote['previous_close']))>.011:
        raise ValueError('Previous close implies an unverified corporate-action adjustment')
    bar = raw.loc[target,columns+['Volume']].copy()
    for column in columns:
        bar[column] = round(float(bar[column])*today_factor,2)
    bar['Volume'] = float(bar['Volume'])*100  # Tencent lots -> Sina shares.
    result = pd.concat([history,pd.DataFrame([bar],index=pd.DatetimeIndex([target],name=history.index.name))])
    return result
