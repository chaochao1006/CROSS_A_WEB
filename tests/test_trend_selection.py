import unittest

import pandas as pd

from trend_selection import calculate_trend_metrics, build_trend_selection


class TrendSelectionTests(unittest.TestCase):
    def setUp(self):
        self.dates=pd.bdate_range('2026-07-01',periods=100)
        self.prices=pd.DataFrame({'Close':[100.+i for i in range(100)]},index=self.dates)
        self.end=str(self.dates[-1].date())
        self.start=str(self.dates[-21].date())

    def test_known_means_relative_return_and_score(self):
        result=calculate_trend_metrics(self.prices,self.end,self.start,0.)
        self.assertAlmostEqual(result['ma20'],189.5)
        self.assertAlmostEqual(result['ma60'],169.5)
        self.assertAlmostEqual(result['ma60_previous5'],164.5)
        self.assertAlmostEqual(result['excess_return20'],(199/179-1)*100)
        self.assertEqual([result[k] for k in ['trend_score','relative_score','anti_chase_score','total_score']],[8,4.5,4.,16.5])

    def test_continuous_strength_scoring_is_bounded_and_finer_than_binary_points(self):
        own=(199/179-1)*100
        scores=[calculate_trend_metrics(self.prices,self.end,self.start,own-excess)['relative_score']
                for excess in [-1,0,1,2,5,15,25]]
        self.assertEqual(scores,[0.,0.,.4,.8,2.,6.,6.])
        result=calculate_trend_metrics(self.prices,self.end,self.start,-100.)
        self.assertTrue(0<=result['total_score']<=20)

    def test_no_future_bars_and_insufficient_history(self):
        future=pd.concat([self.prices,pd.DataFrame({'Close':[9999.]},index=[self.dates[-1]+pd.Timedelta(days=1)])])
        self.assertEqual(calculate_trend_metrics(future,self.end,self.start,0.),
                         calculate_trend_metrics(self.prices,self.end,self.start,0.))
        with self.assertRaises(ValueError):
            calculate_trend_metrics(self.prices.iloc[-64:],self.end,self.start,0.)
        with self.assertRaises(ValueError):
            calculate_trend_metrics(self.prices.iloc[:-1],self.end,self.start,0.)

    def test_stretched_and_below_average_receive_no_chase_points(self):
        for price in [300.,50.]:
            frame=self.prices.copy();frame.iloc[-1,0]=price
            result=calculate_trend_metrics(frame,self.end,self.start,0.)
            self.assertEqual(result['anti_chase_score'],0)

    def test_ranking_closeness_tiebreak_filters_and_missing_data(self):
        metrics=calculate_trend_metrics(self.prices,self.end,self.start,0.)
        base={'health':'正常','data_date':self.end,'state':'持有','pe_ttm':20,
              'signal':'买入','tracking_state':'当日名单','trend_metrics':metrics}
        rows=[{**base,'ticker':'000001'},
              {**base,'ticker':'000002','trend_metrics':{**metrics,'distance_ma20_pct':3.}},
              {**base,'ticker':'000003','health':'更新失败'},
              {**base,'ticker':'000004','pe_ttm':101},
              {**base,'ticker':'000005','state':'观望'},
              {**base,'ticker':'000006','trend_metrics':{'status':'数据不足','error':'short history'}},
              {**base,'ticker':'000007','signal':'','recent_buy':'有','tracking_state':'延续跟踪'},
              {**base,'ticker':'000008','trend_metrics':{'status':'正常','total_score':7}}]
        result=build_trend_selection(rows,self.end,10,100,{'name':'沪深300'})
        self.assertEqual([r['ticker'] for r in result['records']],['000002','000001','000006','000008'])
        self.assertEqual(result['ranked_count'],2)
        self.assertIsNone(result['records'][-1]['rank'])
        self.assertNotIn('total_score',result['records'][-1])


if __name__=='__main__':
    unittest.main()
