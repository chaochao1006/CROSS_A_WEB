import json
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
import requests
from streamlit.testing.v1 import AppTest

from bottom_volume_core import RULES, evaluate, is_mainboard, valid_pe, valid_market_cap, rank_records
from bottom_volume_monitor import adjusted_daily, dated_valuations
import bottom_volume_monitor as monitor


class BottomVolumeTests(unittest.TestCase):
    def master_fixture(self):
        codes = [f'{prefix}{i:03d}' for prefix in ('600', '601', '603', '605') for i in range(1000)][:3193]
        return {code: {'SECURITY_NAME_ABBR': f'股票{code}', 'PE_TTM': None} for code in codes}

    def test_exchange_dns_failure_uses_complete_dated_universe_and_caches_it(self):
        values = self.master_fixture()
        values.update({code: {'SECURITY_NAME_ABBR': '非主板'} for code in ['300001', '688001', '920001', '200001']})
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(monitor, 'DATA_DIR', Path(folder)), \
                patch.object(monitor, 'exchange_mainboard_master', side_effect=requests.ConnectionError('DNS failed')) as exchange, \
                patch.object(monitor, 'dated_valuations', return_value=values) as valuations:
            audit = Path(folder)/'audit'
            pool = monitor.mainboard_master('2026-12-15', audit)
            self.assertEqual(len(pool), 3193)
            self.assertIn('600000', pool)  # Missing PE was not filtered from the master.
            self.assertNotIn('300001', pool)
            self.assertEqual(pool, monitor.mainboard_master('2026-12-15', audit))
            exchange.assert_called_once()
            valuations.assert_called_once_with('2026-12-15', audit)
            source = json.loads((audit/'master-source-2026-12-15.json').read_text(encoding='utf-8'))
            self.assertTrue(source['fallback'])

    def test_incomplete_primary_and_fallback_are_not_saved_as_valid_universe(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(monitor, 'DATA_DIR', Path(folder)), \
                patch.object(monitor, 'exchange_mainboard_master', return_value={'600001': '部分名单'}), \
                patch.object(monitor, 'dated_valuations', return_value={'600001': {'SECURITY_NAME_ABBR': '部分名单'}}):
            with self.assertRaisesRegex(ValueError, '不完整'):
                monitor.mainboard_master('2026-12-15', Path(folder)/'audit')
            self.assertFalse((Path(folder)/'audit/master-2026-12-15.json').exists())

    def test_universe_drop_is_checked_against_recent_complete_count(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(monitor, 'DATA_DIR', Path(folder)):
            target = Path(folder)/'bottom-volume/latest.json'
            target.parent.mkdir()
            target.write_text(json.dumps({'data_date': '2026-12-14', 'master_count': 3500}), encoding='utf-8')
            pool = {code: row['SECURITY_NAME_ABBR'] for code, row in self.master_fixture().items()}
            with self.assertRaisesRegex(ValueError, '减少超过1%'):
                monitor.validate_mainboard_master(pool, '2026-12-15')

    def test_request_retries_transport_errors_with_timeout(self):
        from unittest.mock import Mock
        session, response = Mock(), Mock()
        session.get.side_effect = [requests.ConnectionError('DNS failed'), requests.ConnectionError('reset'), response]
        with patch.object(monitor._local, 'session', session, create=True), patch.object(monitor.time, 'sleep'):
            self.assertIs(monitor.request('https://example.com/list'), response)
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual(session.get.call_args.kwargs['timeout'], (10, 25))

    def test_exchange_dates_are_parsed_instead_of_compared_as_strings(self):
        from unittest.mock import Mock
        sh, sz = Mock(), Mock()
        sh.json.return_value = {'result': [
            {'A_STOCK_CODE': '603284', 'SEC_NAME_CN': '已上市', 'LIST_DATE': '2026-2-9'},
            {'A_STOCK_CODE': '603999', 'SEC_NAME_CN': '未上市', 'LIST_DATE': '2027-01-01'}]}
        sz.content = b'xlsx'
        sz_frame = pd.DataFrame([{'A股代码': '000001', 'A股简称': '深市股票', 'A股上市日期': '1991-04-03'}])
        with patch.object(monitor, 'request', side_effect=[sh, sz]), patch.object(monitor.pd, 'read_excel', return_value=sz_frame):
            self.assertEqual(monitor.exchange_mainboard_master('2026-12-15'),
                             {'603284': '已上市', '000001': '深市股票'})

    def bars(self, close=11., volume=300.):
        dates = pd.bdate_range(end='2026-12-14', periods=270)
        frame = pd.DataFrame({'Open': 10., 'High': 10.3, 'Low': 9.8,
                              'Close': 10., 'Volume': 100.}, index=dates)
        # Earlier high makes the preceding consolidation a relative low.
        frame.iloc[25, frame.columns.get_loc('High')] = 20.
        frame.loc[dates[-1]] = [10., max(close, 11.), min(close, 10.), close, volume]
        return frame

    def test_universe_and_pe_inclusive_boundaries(self):
        for code in ['600000', '601001', '603001', '605001', '000977', '001339', '002015', '003001']:
            self.assertTrue(is_mainboard(code))
        for code in ['688001', '300001', '301001', '920001', '600001.HK', '200001']:
            self.assertFalse(is_mainboard(code))
        for pe in [-200, -172.55, -100, -50, -20, -1, 0, 80, 100, 113.19, 200]:
            self.assertTrue(valid_pe(pe))
        for pe in [-200.01, 200.01, None, float('nan')]:
            self.assertFalse(valid_pe(pe))
        for cap in [1, 79_999_999_999]:
            self.assertTrue(valid_market_cap(cap))
        for cap in [80_000_000_000, 80_000_000_001, 0, -1, None, float('nan')]:
            self.assertFalse(valid_market_cap(cap))

    def test_excludes_today_from_volume_and_consolidation_and_ignores_future(self):
        frame = self.bars()
        row, reason = evaluate(frame, '2026-12-14', '2026-12-11')
        self.assertIsNone(reason)
        self.assertEqual(row['category'], '放量突破')
        self.assertEqual(row['volume_multiple20'], 3.)
        self.assertAlmostEqual(row['box_high'], 10.3)
        frame.loc[pd.Timestamp('2026-12-15')] = [1, 1000, 1, 500, 1e9]
        self.assertEqual(evaluate(frame, '2026-12-14', '2026-12-11')[0], row)
        self.assertEqual(evaluate(self.bars(volume=299.9), '2026-12-14', '2026-12-11')[1], '放量不足3倍')

    def test_resumed_stale_missing_history_and_invalid_ohlc(self):
        frame = self.bars()
        self.assertIn('复牌', evaluate(frame.drop(pd.Timestamp('2026-12-11')), '2026-12-14', '2026-12-11')[1])
        self.assertIn('停牌', evaluate(frame.iloc[:-1], '2026-12-14', '2026-12-11')[1])
        self.assertIn('历史不足', evaluate(frame.iloc[-250:], '2026-12-14', '2026-12-11')[1])
        frame.iloc[-5, frame.columns.get_loc('High')] = 1
        with self.assertRaisesRegex(ValueError, '不一致'):
            evaluate(frame, '2026-12-14', '2026-12-11')

    def test_consolidation_low_position_and_flat_ma_are_required(self):
        frame = self.bars()
        frame.iloc[25, frame.columns.get_loc('High')] = 10.3
        self.assertIn('不在250日低位', evaluate(frame, '2026-12-14', '2026-12-11')[1])
        frame = self.bars()
        frame.iloc[-10, frame.columns.get_loc('High')] = 16
        self.assertIn('振幅', evaluate(frame, '2026-12-14', '2026-12-11')[1])
        frame = self.bars()
        frame.iloc[-11:-1, :4] = [11.5, 11.6, 11.4, 11.5]
        self.assertIn('MA20', evaluate(frame, '2026-12-14', '2026-12-11')[1])

    def test_strict_change_for_both_scans(self):
        for low in (False, True):
            for close in (10.49, 10.50, 10.51):
                row, reason = evaluate(self.bars(close=close), '2026-12-14', '2026-12-11', require_low=low)
                self.assertEqual(row is not None, close > 10.50)
                if not row:
                    self.assertEqual(reason, '当日涨幅未超过5%')

    def test_categories_and_display_priority(self):
        breakout, _ = evaluate(self.bars(), '2026-12-14', '2026-12-11')
        unusual, _ = evaluate(self.bars(close=10.6, volume=400.), '2026-12-14', '2026-12-11')
        weak, reason = evaluate(self.bars(close=9.6, volume=600.), '2026-12-14', '2026-12-11')
        self.assertEqual(unusual['category'], '低位放量异动')
        self.assertIsNone(weak)
        self.assertEqual(reason, '当日涨幅未超过5%')
        weak = {**unusual, 'category': '放量转弱'}
        ordered = rank_records([{**r, 'ticker': code} for r, code in [(weak, '600001'), (unusual, '600002'), (breakout, '600003')]])
        self.assertEqual([r['ticker'] for r in ordered], ['600003', '600002'])

    def test_restored_limits_reject_wide_box_and_sloping_ma(self):
        frame = self.bars()
        frame.iloc[-11:-1, :4] = [10.9, 11., 10.8, 10.9]
        frame.iloc[-15, frame.columns.get_loc('High')] = 13.
        row, reason = evaluate(frame, '2026-12-14', '2026-12-11')
        self.assertIsNone(row)
        self.assertEqual(reason, '此前40日振幅超过25%')
        frame.iloc[-15, frame.columns.get_loc('High')] = 10.3
        self.assertEqual(evaluate(frame, '2026-12-14', '2026-12-11')[1], 'MA20近10日变化超过±3.5%')

    def test_new_limits_accept_box_below25_and_ma_below3point5(self):
        frame = self.bars(close=11.3)
        frame.iloc[-11:-1, :4] = [10.68, 10.8, 10.6, 10.68]
        frame.iloc[-15, frame.columns.get_loc('High')] = 12.2
        row, reason = evaluate(frame, '2026-12-14', '2026-12-11')
        self.assertIsNone(reason)
        self.assertGreater(row['box_amplitude_pct'], 20)
        self.assertLessEqual(row['box_amplitude_pct'], 25)
        self.assertGreater(row['ma20_change10_pct'], 3)
        self.assertLessEqual(row['ma20_change10_pct'], 3.5)

    def test_sideways_disables_only_low_filter_without_mutating_parameters(self):
        frame = self.bars()
        frame.iloc[25, frame.columns.get_loc('High')] = 10.3
        before = dict(RULES)
        self.assertEqual(evaluate(frame, '2026-12-14', '2026-12-11')[1], '不在250日低位区域')
        row, reason = evaluate(frame, '2026-12-14', '2026-12-11', require_low=False)
        self.assertIsNone(reason)
        self.assertEqual(row['category'], '放量突破')
        frame.iloc[-1, frame.columns.get_loc('Volume')] = 299
        self.assertEqual(evaluate(frame, '2026-12-14', '2026-12-11', require_low=False)[1], '放量不足3倍')
        self.assertEqual(RULES, before)
        low = self.bars()
        self.assertEqual(evaluate(low, '2026-12-14', '2026-12-11'),
                         evaluate(low, '2026-12-14', '2026-12-11', require_low=False))

    def test_module_runs_save_separate_snapshots_and_histories(self):
        frame = self.bars()
        frame.iloc[25, frame.columns.get_loc('High')] = 10.3
        values = {'600001': {'SECURITY_NAME_ABBR': '测试', 'PE_TTM': 20,
                            'TOTAL_MARKET_CAP': 1e9, 'CLOSE_PRICE': 11.}}
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(monitor, 'DATA_DIR', Path(folder)), \
                patch.object(monitor, 'mainboard_master', return_value={'600001': '测试'}), \
                patch.object(monitor, 'dated_valuations', return_value=values), \
                patch.object(monitor, 'session_context', return_value=('2026-12-14', '2026-12-15')), \
                patch.object(monitor, 'a_trade_dates', return_value=frame.index), \
                patch.object(monitor, 'init_decoder'), \
                patch.object(monitor, 'raw_daily', return_value=frame), \
                patch.object(monitor, 'adjusted_daily', return_value=frame):
            bottom = monitor.run('2026-12-14')
            baseline = (Path(folder)/'bottom-volume/latest.json').read_bytes()
            sideways = monitor.run('2026-12-14', require_low=False)
            monitor.run('2026-12-14', require_low=False)
            self.assertEqual(bottom['records'], [])
            self.assertEqual(len(sideways['records']), 1)
            self.assertEqual(sideways['module'], 'sideways-volume')
            self.assertFalse(sideways['low_filter_enabled'])
            self.assertEqual(sideways['rules'], bottom['rules'])
            self.assertEqual((Path(folder)/'bottom-volume/latest.json').read_bytes(), baseline)
            history = json.loads((Path(folder)/'sideways-volume/history.json').read_text(encoding='utf-8'))
            self.assertEqual(history['module'], 'sideways-volume')
            self.assertEqual(len(history['records']), 1)

    def test_sideways_dashboard_has_own_data_and_no_low_requirement(self):
        row, _ = evaluate(self.bars(), '2026-12-14', '2026-12-11')
        row = {**row, 'ticker': '600001', 'company_name': '横盘测试', 'rank': 1}
        snapshot = {'module': 'sideways-volume', 'schema_version': 1, 'data_date': '2026-12-14',
                    'low_filter_enabled': False, 'records': [row]}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'SUPER_TREND_DATA_DIR': folder}):
            target = Path(folder)/'sideways-volume'
            target.mkdir()
            (target/'latest.json').write_text(json.dumps(snapshot), encoding='utf-8')
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'streamlit_app.py')).run(timeout=15)
            app.sidebar.radio[0].set_value('横盘爆量').run(timeout=15)
            self.assertFalse(app.exception)
            self.assertEqual(app.title[0].value, '横盘爆量 股票监控')
            self.assertEqual(app.dataframe[0].value['名称'].tolist(), ['横盘测试'])
            self.assertTrue(any('取消低位35%筛选' in x.value for x in app.markdown))
            app.sidebar.radio[0].set_value('底部爆量').run(timeout=15)
            self.assertIn('等待首次底部爆量扫描', app.info[0].value)

    def test_adjustment_keeps_real_dates_and_volume_and_ignores_future_factor(self):
        frame = self.bars()
        with tempfile.TemporaryDirectory() as folder:
            audit = Path(folder)
            path = audit/'2026-12-14'/'600001-hfq.json'
            path.parent.mkdir()
            path.write_text(json.dumps({'data': [
                {'d': '1990-01-01', 'f': '1'}, {'d': '2026-11-01', 'f': '2'},
                {'d': '2026-12-15', 'f': '999'}]}), encoding='utf-8')
            result = adjusted_daily(frame, '600001', '2026-12-14', audit)
            self.assertTrue(result.index.equals(frame.index))  # Nov 1 was not a trading bar.
            self.assertTrue(result.Volume.equals(frame.Volume))
            self.assertEqual(result.Close.iloc[-1], frame.Close.iloc[-1])
            self.assertEqual(result.Close.iloc[0], frame.Close.iloc[0]/2)

    def test_dated_pe_rejects_partial_or_wrong_date_source(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch('bottom_volume_monitor.request') as request:
                request.return_value.json.return_value = {'success': True, 'result': {
                    'pages': 1, 'count': 5582, 'data': []}}
                with self.assertRaisesRegex(ValueError, '不完整'):
                    dated_valuations('2026-12-14', Path(folder))
            path = Path(folder)/'valuations-cap-2026-12-14.json'
            path.write_text(json.dumps([{'SECURITY_CODE': '600001', 'TRADE_DATE': '2026-12-15'}]), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '日期不符'):
                dated_valuations('2026-12-14', Path(folder))

    def test_dashboard_reads_dated_snapshot_without_fetching_market_data(self):
        row, _ = evaluate(self.bars(), '2026-12-14', '2026-12-11')
        row = {**row, 'ticker': '600001', 'company_name': '测试', 'pe_ttm': -10, 'rank': 1}
        snapshot = {'module': 'bottom-volume', 'schema_version': 1, 'data_date': '2026-12-14',
                    'stock_pool_count': 20, 'failure_count': 1,
                    'records': [row, {**row, 'ticker': '600002', 'category': '放量转弱'}],
                    'category_counts': {'放量突破': 1}}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'SUPER_TREND_DATA_DIR': folder}):
            target = Path(folder)/'bottom-volume'
            target.mkdir()
            (target/'latest.json').write_text(json.dumps(snapshot), encoding='utf-8')
            (target/'history.json').write_text(json.dumps({'records': snapshot['records']}), encoding='utf-8')
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'streamlit_app.py')).run(timeout=15)
            app.sidebar.radio[0].set_value('底部爆量').run(timeout=15)
            self.assertFalse(app.exception)
            self.assertEqual(app.title[0].value, '底部爆量 股票监控')
            self.assertIn('2026-12-14', app.caption[1].value)
            self.assertEqual(app.dataframe[0].value['代码'].tolist(), ['600001'])
            self.assertEqual(app.dataframe[1].value['代码'].tolist(), ['600001'])
            self.assertEqual(len(app.metric), 4)
            self.assertIn('获取失败1只', app.warning[0].value)
