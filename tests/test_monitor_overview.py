import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from monitor_overview import overview_rows, write_status


class OverviewTests(unittest.TestCase):
    def save(self, folder, name, value):
        path=Path(folder)/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')

    def test_failed_run_does_not_disguise_previous_healthy_data(self):
        with tempfile.TemporaryDirectory() as folder:
            self.save(folder,'bottom-volume/latest.json',{'module':'bottom-volume','schema_version':1,
                'data_date':'2026-12-16','stock_pool_count':2637,'failure_count':0,'records':[]})
            r=overview_rows(folder,{'expected_date':'2026-12-17','outcomes':{'bottom':'failure'}})[6]
            self.assertEqual(r['本次运行'],'运行失败')
            self.assertEqual(r['数据状态'],'行情未更新')
            self.assertIn('此前运行',r['说明'])

    def test_zero_triggers_is_healthy_and_skipped_is_not_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            self.save(folder,'sideways-volume/latest.json',{'module':'sideways-volume','schema_version':1,
                'data_date':'2026-12-17','stock_pool_count':2636,'failure_count':0,'records':[]})
            r=overview_rows(folder,{'expected_date':'2026-12-17','outcomes':{'sideways':'success'}})[7]
            self.assertEqual(r['本次运行'],'运行成功')
            self.assertEqual(r['数据状态'],'数据正常')
            self.assertEqual(r['触发数量'],0)
            self.assertEqual(overview_rows(folder,{'outcomes':{'sideways':'skipped'}})[7]['本次运行'],'本次未运行')

    def test_missing_data_and_unknown_outcomes_are_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            self.save(folder,'latest.json',{'module':'old-app','schema_version':1})
            self.assertTrue(all(r['数据状态']=='暂无有效数据' for r in overview_rows(folder)))
            self.assertTrue(all(r['本次运行']=='未记录' for r in overview_rows(folder)))

    def test_calendar_failure_still_saves_actual_run_failure(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{'MONITOR_OUTCOMES':'{"bottom":"failure"}'}), \
                patch('super_trend_core.session_context',side_effect=RuntimeError('calendar offline')):
            write_status(Path(folder))
            p=json.loads((Path(folder)/'last_run_status.json').read_text(encoding='utf-8'))
            self.assertEqual(p['outcomes']['bottom'],'failure')
            self.assertEqual(p['calendar_error'],'calendar offline')

    def test_default_page_is_overview_with_eight_modules(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{'SUPER_TREND_DATA_DIR':folder}):
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'streamlit_app.py')).run(timeout=20)
            self.assertFalse(app.exception)
            self.assertEqual(app.sidebar.radio[0].options[0],'总览')
            self.assertEqual(app.sidebar.radio[0].value,'总览')
            self.assertEqual(app.title[0].value,'A股监控总览')
            self.assertEqual(len(app.dataframe[0].value),8)
