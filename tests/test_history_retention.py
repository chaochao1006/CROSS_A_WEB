from datetime import date, datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from history_retention import HISTORY_FILES, history_cutoff, keep_history, prune_saved_histories
from super_trend_core import merge_history


class RetentionTests(unittest.TestCase):
    def test_beijing_calendar_boundary_and_inclusive_cutoff(self):
        self.assertEqual(history_cutoff(date(2026,12,31)),'2023-01-01')
        self.assertEqual(history_cutoff(datetime(2026,12,31,16,tzinfo=timezone.utc)),'2024-01-01')
        rows=[{'data_date':d} for d in ['2022-12-31','2023-01-01','2024-01-01']]
        self.assertEqual(keep_history(rows,date(2026,12,11)),rows[1:])
        self.assertEqual(keep_history(rows,date(2027,1,1)),rows[-1:])

    def test_all_module_histories_pruned_without_touching_latest_signals(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in HISTORY_FILES:
                path=Path(folder)/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps({'records':[{'data_date':'2023-12-31'},{'data_date':'2024-01-01'}]}),encoding='utf-8')
                path.with_name('latest.json').write_text('unchanged',encoding='utf-8')
            removed=prune_saved_histories(folder,date(2027,1,1))
            self.assertEqual(len(removed),len(HISTORY_FILES))
            self.assertTrue(all(n==1 for n in removed.values()))
            for name in HISTORY_FILES:
                path=Path(folder)/name
                self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['records'],[{'data_date':'2024-01-01'}])
                self.assertEqual(path.with_name('latest.json').read_text(encoding='utf-8'),'unchanged')

    def test_history_within_window_is_not_limited_to_one_thousand(self):
        events=[{'ticker':str(i),'data_date':'2026-12-10','signal':'买入'} for i in range(1100)]
        self.assertEqual(len(merge_history([],events)),1100)
