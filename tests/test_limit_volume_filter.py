import unittest
import pandas as pd
from limit_volume_filter import volume_confirmation, qualifies_entry


class VolumeFilterTests(unittest.TestCase):
    def test_threshold_bands_exclude_today_and_future(self):
        dates = pd.bdate_range('2026-10-01', periods=22)
        for multiple, label in [(2,'未达2.5倍'),(2.499,'未达2.5倍'),(2.5,'明显放量'),(2.999,'明显放量'),
                                (3,'大幅放量'),(4,'爆量'),(5,'极端爆量')]:
            with self.subTest(multiple=multiple):
                frame = pd.DataFrame({'Volume':[100.]*20+[100*multiple,999999.]},index=dates)
                result = volume_confirmation(frame,str(dates[20].date()))
                self.assertEqual(result['volume_mean20_prior'],100.)
                self.assertEqual(result['volume_label'],label)
                self.assertEqual(result['volume_pass'],multiple>=2.5)
                self.assertAlmostEqual(result['volume_multiple20'],multiple)

    def test_missing_history_stale_or_invalid_volume_cannot_pass(self):
        dates = pd.bdate_range('2026-10-01',periods=21)
        frame = pd.DataFrame({'Volume':[100.]*20+[200.]},index=dates)
        for invalid in [frame.iloc[1:],frame.iloc[:-1],frame.assign(Volume=float('nan')),
                        frame.assign(Volume=0),pd.concat([frame,frame.iloc[-1:]])]:
            self.assertFalse(volume_confirmation(invalid,str(dates[-1].date()))['volume_pass'])

    def test_retained_prior_buy_and_stale_data_are_not_entries(self):
        row = {'health':'正常','data_date':'2026-12-03','pool_date':'2026-12-03',
               'tracking_state':'当日名单','signal':'买入','volume_pass':True,
               'volume_multiple20':2.5,'pool_price_verified':True}
        self.assertTrue(qualifies_entry(row,'2026-12-03'))
        for changed in [{'tracking_state':'延续跟踪'},{'pool_date':'2026-12-02'},
                        {'data_date':'2026-12-02'},{'signal':''},{'volume_pass':False},
                        {'health':'更新失败'},{'pool_price_verified':False},{'volume_multiple20':2.499}]:
            self.assertFalse(qualifies_entry({**row,**changed},'2026-12-03'))
