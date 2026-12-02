import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP=Path(__file__).resolve().parents[1]/'streamlit_app.py'


class DashboardTests(unittest.TestCase):
    def test_st_limit_trial_shows_dated_results_separately_from_today(self):
        base={'company_name':'fixture','health':'正常','state':'持有','signal':'买入','pe_ttm':20.,
              'tracking_state':'当日名单','data_date':'2026-11-26','pool_date':'2026-11-26'}
        current={**base,'ticker':'000001'}
        retained={**base,'ticker':'605488','tracking_state':'延续跟踪','pool_date':'2026-11-24'}
        snapshot={'module':'st-limit','schema_version':2,'mode':'historical-trial','only_buy':True,
                  'as_of':'2026-11-26','pool_date':'2026-11-26',
                  'lookback_dates':['2026-11-23','2026-11-24','2026-11-25'],
                  'coverage_note':'fixture','records':[current,retained,
                      {**current,'ticker':'000004','health':'行情过期/停牌'},
                      {**current,'ticker':'000005','state':'观望'},
                      {**current,'ticker':'000006','pe_ttm':101.}],
                  'triggers':[retained,{**current,'ticker':'000003','signal':'卖出'},current],
                  'recent_buys':[],'current_pool_count':1,'failure_count':0}
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SUPER_TREND_DATA_DIR':folder}):
            target=Path(folder)/'st-limit'
            target.mkdir()
            (target/'trial.json').write_text(json.dumps(snapshot),encoding='utf-8')
            app=AppTest.from_file(str(APP)).run(timeout=15)
            app.sidebar.radio[0].set_value('st-板').run(timeout=15)
            self.assertFalse(app.exception)
            self.assertIn('历史试跑',app.info[0].value)
            self.assertIn('2026-11-26',app.info[0].value)
            self.assertEqual(len(app.dataframe),8)
            self.assertEqual(app.dataframe[0].value['代码'].tolist(),['000001'])
            self.assertEqual(app.dataframe[1].value['代码'].tolist(),['605488'])
            self.assertIn('历史买入触发日',app.dataframe[2].value.columns)
            preview=app.dataframe[3].value
            self.assertEqual(preview['代码'].tolist(),['000001','605488'])
            self.assertTrue(preview['优选排名'].eq('待计算').all())
            self.assertTrue(preview['成交额过滤'].eq('待核验').all())
            app.selectbox[0].set_value('延续跟踪').run(timeout=15)
            self.assertFalse(app.exception)
            self.assertEqual(app.dataframe[3].value['代码'].tolist(),['605488'])

    def test_st_limit_preview_does_not_present_existing_signals_as_live_data(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SUPER_TREND_DATA_DIR':folder}):
            (Path(folder)/'latest.json').write_text(json.dumps({'module':'super-trend',
                'schema_version':1,'data_interval':'1d','records':[],
                'triggers':[{'ticker':'000977','signal':'买入'}]}),encoding='utf-8')
            target=Path(folder)/'st-limit'
            target.mkdir()
            (target/'trial.json').write_text(json.dumps({'module':'st-limit','schema_version':1,
                'mode':'historical-trial','as_of':'2026-11-26','pool_date':'2026-11-25'}),encoding='utf-8')
            app=AppTest.from_file(str(APP)).run(timeout=15)
            app.sidebar.radio[0].set_value('st-板').run(timeout=15)
            self.assertFalse(app.exception)
            self.assertEqual(app.title[0].value,'st-板 股票监控')
            self.assertIn('等待首次 st-板 更新',app.info[0].value)
            self.assertEqual(len(app.metric),0)
            self.assertEqual(len(app.dataframe),0)

    def test_old_snapshot_is_not_shown_as_supertrend(self):
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SUPER_TREND_DATA_DIR':folder}):
            (Path(folder)/'latest.json').write_text(json.dumps({'app':'A-CROSS','triggered':[{'ticker':'000977'}]}),encoding='utf-8')
            app=AppTest.from_file(str(APP)).run(timeout=15)
            self.assertFalse(app.exception)
            self.assertEqual(len(app.subheader),0)
            self.assertIn('首次Supertrend',app.info[0].value)

    def test_triggers_and_two_state_tables_exclude_errors(self):
        base={'ticker':'000977','company_name':'浪潮信息','market':'A','data_date':'2026-11-02','close':54.26,'supertrend':61.2,'health':'正常'}
        snapshot={'module':'super-trend','schema_version':1,'data_interval':'1d','stock_pool_count':3,
                  'run_time_cn':'2026-11-03T10:00:00+08:00','market_dates':{'A':'2026-11-02'},
                  'records':[{**base,'state':'持有'},{**base,'ticker':'603629','state':'观望'},
                             {**base,'ticker':'600183','state':None,'health':'更新失败','error':'offline'}],
                  'triggers':[{**base,'signal':'买入','execution_date':'2026-11-03'}]}
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'SUPER_TREND_DATA_DIR':folder}):
            (Path(folder)/'latest.json').write_text(json.dumps(snapshot),encoding='utf-8')
            app=AppTest.from_file(str(APP)).run(timeout=15)
            self.assertFalse(app.exception)
            self.assertEqual(len(app.subheader),3)
            self.assertEqual(app.subheader[0].value,'当日触发记录')
            self.assertIn('持有（1只）',app.subheader[1].value)
            self.assertIn('观望（1只）',app.subheader[2].value)
            self.assertEqual(app.dataframe[0].value.iloc[0]['触发信号'],'买入')
            self.assertEqual(app.dataframe[1].value.iloc[0]['代码'],'000977')
            self.assertEqual(app.dataframe[2].value.iloc[0]['代码'],'603629')


if __name__=='__main__':
    unittest.main()
