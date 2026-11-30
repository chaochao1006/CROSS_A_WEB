import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

import st_limit_monitor as monitor


class LimitTrialTests(unittest.TestCase):
    def test_five_day_retention_and_prior_three_sessions_exclude_today(self):
        dates = pd.bdate_range('2026-11-02', '2026-12-10')
        target = pd.Timestamp('2026-11-26')
        pos = dates.get_loc(target)
        bars = pd.DataFrame({'Open':10., 'High':10., 'Low':10., 'Close':10., 'Volume':100.}, index=dates[:pos+1])
        indicators = bars.copy()
        indicators['event'] = ''
        indicators['direction'] = 1
        indicators['supertrend'] = 9.
        indicators.loc[dates[pos-3], 'event'] = '买入'
        indicators.loc[dates[pos], 'event'] = '买入'

        def pool(day, audit):
            rows = {}
            if day == str(dates[pos-6].date()):
                rows['000001'] = {'c':'000001', 'n':'old', 'p':10000, 'lbc':1}
            if day == str(dates[pos-1].date()):
                rows['000002'] = {'c':'000002', 'n':'current', 'p':10000, 'lbc':1}
                rows['000003'] = {'c':'000003', 'n':'reentered', 'p':10000, 'lbc':1}
            if day == str(dates[pos-5].date()):
                rows['000003'] = {'c':'000003', 'n':'reentered', 'p':10000, 'lbc':1}
            return rows, {'requested_date':day}

        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(monitor, 'a_trade_dates', return_value=dates), \
                patch.object(monitor, 'fetch_limit_pool', side_effect=pool), \
                patch.object(monitor, '_daily_block', return_value=bars), \
                patch.object(monitor, 'completed_prices', return_value=(bars, 'fixture', 'fixture')), \
                patch.object(monitor, 'calculate_supertrend', return_value=indicators):
            result = monitor.run_trial('2026-11-26', Path(folder))
        rows = {r['ticker']:r for r in result['records']}
        self.assertEqual(result['failure_count'], 0)
        self.assertEqual(rows['000001']['remaining_sessions'], 1)
        self.assertEqual(rows['000001']['expiry_date'], '2026-11-26')
        self.assertEqual(rows['000003']['tracking_state'], '当日名单')
        self.assertIsNone(rows['000003']['remaining_sessions'])
        self.assertEqual(len(result['triggers']), 3)
        self.assertEqual(len(result['recent_buys']), 2)
        self.assertTrue(all(r['sessions_ago']==3 for r in result['recent_buys']))
        self.assertNotIn('000001', [r['ticker'] for r in result['recent_buys']])


if __name__ == '__main__':
    unittest.main()
