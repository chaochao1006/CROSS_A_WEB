import unittest
import pandas as pd

from closed_daily_completion import complete_sina_hfq_session


class ClosedDailyCompletionTests(unittest.TestCase):
    def setUp(self):
        self.history=pd.DataFrame({'Open':[20.],'High':[22.],'Low':[18.],'Close':[21.],'Volume':[10000.]},
                                  index=pd.to_datetime(['2026-12-02']))
        self.raw=pd.DataFrame({'Open':[10.,11.],'High':[11.,12.],'Low':[9.,10.],
                               'Close':[10.5,11.5],'Volume':[100.,150.]},
                              index=pd.to_datetime(['2026-12-02','2026-12-03']))
        self.factors=pd.DataFrame({'date':['2020-01-01','2026-12-04'],'hfq_factor':[2.,99.]})
        self.quote={'time':'20261203150500','Open':11.,'High':12.,'Low':10.,'Close':11.5,'previous_close':10.5}

    def call(self,**changes):
        args={'history':self.history,'raw':self.raw,'factors':self.factors,'quote':self.quote,
              'expected':'2026-12-03','previous':'2026-12-02'}
        args.update(changes)
        return complete_sina_hfq_session(**args)

    def test_same_basis_completion_and_future_factor_exclusion(self):
        result=self.call()
        self.assertEqual(result.iloc[-1].Close,23.)
        self.assertEqual(result.iloc[-1].Volume,15000.)
        pd.testing.assert_frame_equal(result.iloc[:-1],self.history)

    def test_reject_intraday_stale_quote_ohlc_mismatch_and_unknown_action(self):
        for quote in [{**self.quote,'time':'20261203145900'},
                      {**self.quote,'time':'20261202160000'},
                      {**self.quote,'Close':12.},
                      {**self.quote,'previous_close':5.25}]:
            with self.subTest(quote=quote),self.assertRaises(ValueError):
                self.call(quote=quote)
        with self.assertRaises(ValueError):
            self.call(raw=self.raw.iloc[:1])
        with self.assertRaises(ValueError):
            self.call(previous='2026-12-01')

    def test_verified_new_factor_is_applied_before_normalization(self):
        factors=pd.DataFrame({'date':['2020-01-01','2026-12-03'],'hfq_factor':[2.,4.]})
        result=self.call(factors=factors,quote={**self.quote,'previous_close':5.25})
        self.assertEqual(result.iloc[-1].Close,46.)


if __name__=='__main__':
    unittest.main()
