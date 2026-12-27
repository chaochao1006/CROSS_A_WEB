import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import pandas as pd

import st_limit_monitor as monitor


class LimitTrialTests(unittest.TestCase):
    def test_dated_complete_pool_archive_can_be_reused_without_a_network_call(self):
        payload={'data':{'tc':1,'pool':[{'c':'000001','n':'fixture','p':10000}],'qdate':20261202}}
        with tempfile.TemporaryDirectory() as folder,patch.object(monitor.requests,'get') as get:
            root=Path(folder);audit=root/'audit';audit.mkdir()
            archive=root/'pools';archive.mkdir()
            path=archive/'2026-12-01.json'
            path.write_text(json.dumps({'requested_date':'2026-12-01','payload':payload}),encoding='utf-8')
            rows,metadata=monitor.fetch_limit_pool('2026-12-01',audit,archive_dir=archive)
            self.assertEqual(set(rows),{'000001'})
            self.assertTrue(metadata['count_verified'])
            self.assertTrue((audit/'limit-up-2026-12-01.json').exists())
            get.assert_not_called()
            (audit/'limit-up-2026-12-01.json').unlink()
            path.write_text(json.dumps({'requested_date':'2026-11-30','payload':payload}),encoding='utf-8')
            response=Mock();response.json.return_value=payload;get.return_value=response
            monitor.fetch_limit_pool('2026-12-01',audit,archive_dir=archive)
            get.assert_called_once()
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['requested_date'],'2026-12-01')

    def test_pe_boundaries_negatives_missing_values_and_dated_price_alignment(self):
        for value in [10,10.01,50,100]:
            self.assertTrue(monitor.pe_in_range(value))
        for value in [-30,-20,-1,0,9.99,100.01,None,'-',float('nan'),float('inf')]:
            self.assertFalse(monitor.pe_in_range(value))
        pool={str(i):{'p':10000} for i in range(6)}
        valuations={(str(i),'2026-12-01'):{'PE_TTM':pe,'CLOSE_PRICE':10.}
                    for i,pe in enumerate([10,100,9.99,101,None,20])}
        valuations[('5','2026-12-01')]['CLOSE_PRICE']=11.
        kept,counts=monitor.filter_pool_by_pe(pool,'2026-12-01',valuations)
        self.assertEqual(set(kept),{'0','1'})
        self.assertEqual(counts,{'pe_pass_count':2,'pe_excluded_count':2,'pe_missing_count':2})
        self.assertEqual(monitor.filter_pool_by_pe(pool,'2026-11-30',valuations)[0],{})

    def test_sina_fallback_uses_full_adjusted_history_and_rejects_stale_dates(self):
        dates=pd.bdate_range('2026-11-02','2026-12-01')
        adjusted=pd.DataFrame({'date':dates,'open':40.,'high':42.,'low':38.,'close':40.,'volume':1000.})
        raw=pd.DataFrame({'Open':[20.],'High':[21.],'Low':[19.],'Close':[20.],'Volume':[1000.]},index=dates[-1:])
        with patch.object(monitor.ak,'stock_zh_a_daily',return_value=adjusted), \
                patch.object(monitor,'_daily_block',return_value=raw):
            result,source,_=monitor.sina_completed_prices('000034','2026-12-01')
            self.assertEqual(len(result),len(dates))
            self.assertEqual(result.iloc[-1].Close,20.)
            self.assertEqual(result.iloc[0].High,21.)
            self.assertIn('新浪',source)
        with patch.object(monitor.ak,'stock_zh_a_daily',return_value=adjusted.iloc[:-1]):
            with self.assertRaisesRegex(ValueError,'lacks the target'):
                monitor.sina_completed_prices('000034','2026-12-01')

    def test_duplicate_cache_and_responses_are_retried_instead_of_losing_stocks(self):
        first={'c':'000001','n':'first','p':10000}
        missing={'c':'605488','n':'second','p':51450}
        invalid={'data':{'tc':2,'pool':[first,first]}}
        valid={'data':{'tc':2,'pool':[first,missing],'qdate':20261130}}
        with self.assertRaises(ValueError):
            monitor.validate_limit_pool(invalid)
        with self.assertRaises(ValueError):
            monitor.validate_limit_pool({'data':{'tc':2,'pool':[first]}})
        response=Mock()
        response.json.side_effect=[invalid,valid]
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(monitor.requests,'get',return_value=response) as get, \
                patch.object(monitor.time,'sleep'):
            path=Path(folder)/'limit-up-2026-11-24.json'
            path.write_text(json.dumps(invalid),encoding='utf-8')
            rows,metadata=monitor.fetch_limit_pool('2026-11-24',Path(folder))
            self.assertEqual(set(rows),{'000001','605488'})
            self.assertEqual(get.call_count,2)
            self.assertIn('_',get.call_args.kwargs['params'])
            self.assertTrue(metadata['count_verified'])
            self.assertEqual(len(monitor.validate_limit_pool(json.loads(path.read_text(encoding='utf-8')))),2)

    def test_today_only_at_calendar_end_and_prior_three_sessions_exclude_today(self):
        dates = pd.bdate_range('2026-10-01', '2026-12-10')
        target = pd.Timestamp('2026-11-26')
        pos = dates.get_loc(target)
        bars = pd.DataFrame({'Open':10., 'High':10., 'Low':10., 'Close':10., 'Volume':100.}, index=dates[:pos+1])
        bars.loc[target,'Volume'] = 250.
        indicators = bars.copy()
        indicators['event'] = ''
        indicators['direction'] = 1
        indicators['supertrend'] = 9.
        indicators.loc[dates[pos-3], 'event'] = '买入'
        indicators.loc[dates[pos], 'event'] = '买入'

        def pool(day, audit, archive_dir=None):
            rows = {}
            if day == str(dates[pos-5].date()):
                rows['000001'] = {'c':'000001', 'n':'old', 'p':10000, 'lbc':1}
            if day == str(dates[pos].date()):
                rows['000002'] = {'c':'000002', 'n':'current', 'p':10000, 'lbc':1}
                rows['000003'] = {'c':'000003', 'n':'reentered', 'p':10000, 'lbc':1}
            if day == str(dates[pos-4].date()):
                rows['000003'] = {'c':'000003', 'n':'reentered', 'p':10000, 'lbc':1}
            return rows, {'requested_date':day}

        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(monitor, 'a_trade_dates', return_value=dates), \
                patch.object(monitor, 'session_context', return_value=('2026-11-30','2026-12-01')), \
                patch.object(monitor, 'fetch_pe_history', return_value={
                    (code,str(day.date())):{'PE_TTM':10.,'CLOSE_PRICE':10.}
                    for code in ['000001','000002','000003'] for day in dates}), \
                patch.object(monitor, 'fetch_limit_pool', side_effect=pool), \
                patch.object(monitor, '_daily_block', return_value=bars), \
                patch.object(monitor, 'completed_prices', return_value=(bars, 'fixture', 'fixture')), \
                patch.object(monitor, 'calculate_supertrend', return_value=indicators):
            with patch.object(monitor, 'a_trade_dates', return_value=dates[:pos+1]):
                result = monitor.run_trial('2026-11-26', Path(folder))
            indicators.loc[target, 'event'] = '卖出'
            indicators.loc[target, 'direction'] = -1
            sell_result = monitor.run_trial('2026-11-26', Path(folder)/'sell-only')
        rows = {r['ticker']:r for r in result['records']}
        self.assertEqual(result['failure_count'], 0)
        self.assertEqual(result['as_of'], result['pool_date'])
        self.assertEqual([r['requested_date'] for r in result['pool_sources']], ['2026-11-26'])
        self.assertEqual(set(rows), {'000002','000003'})
        self.assertEqual(result['strategy']['carry_sessions'], 0)
        self.assertTrue(all(r['tracking_state']=='当日名单' and not r['execution_date'] for r in rows.values()))
        self.assertTrue(all(r['execution_date']=='2026-11-27' for r in sell_result['records']))
        self.assertEqual({r['ticker'] for r in result['triggers']}, {'000002','000003'})
        self.assertTrue(all(r['volume_label']=='明显放量' for r in result['triggers']))
        self.assertEqual(result['volume_filter']['min_multiple'],2.5)
        self.assertEqual(sell_result['triggers'], [])
        self.assertTrue(all(r['signal'] == '' for r in sell_result['records']))
        self.assertEqual(len(result['recent_buys']), 2)
        self.assertTrue(all(r['sessions_ago']==3 for r in result['recent_buys']))
        self.assertNotIn('000001', [r['ticker'] for r in result['recent_buys']])

    def test_premarket_weekend_and_close_buffer_use_latest_completed_session(self):
        dates = pd.bdate_range('2026-11-02', '2026-12-10')
        with patch('super_trend_core.a_trade_dates', return_value=dates):
            for now, expected in [('2026-11-29T12:00:00+08:00','2026-11-27'),
                                  ('2026-11-30T09:00:00+08:00','2026-11-27'),
                                  ('2026-11-30T15:14:00+08:00','2026-11-27'),
                                  ('2026-11-30T15:15:00+08:00','2026-11-30')]:
                with self.subTest(now=now):
                    self.assertEqual(monitor.resolve_as_of(now=now), expected)
            with self.assertRaises(ValueError):
                monitor.resolve_as_of('2026-11-30', '2026-11-30T09:00:00+08:00')

    def test_daily_history_deduplicates_and_does_not_promote_prior_buys(self):
        buy={'ticker':'000001','data_date':'2026-11-26','signal':'买入'}
        snapshot={'module':'st-limit','schema_version':2,'mode':'daily',
                  'as_of':'2026-11-26','generated_at_cn':'fixture','triggers':[buy],
                  'recent_buys':[{'ticker':'000002','buy_date':'2026-11-25'}]}
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)
            monitor.save_results(output,snapshot)
            monitor.save_results(output,snapshot)
            history=json.loads((output/'history.json').read_text(encoding='utf-8'))
            self.assertEqual(history['records'],[buy])
            self.assertTrue((output/'latest.json').exists())


if __name__ == '__main__':
    unittest.main()
