import unittest
import pandas as pd
from bullish_ob import Block
from ob_monitor import replay


class TrackingTests(unittest.TestCase):
    def simulate(self, prices, levels=(), common=False, cutoff='2026-01-01', breaks=None):
        frame=pd.DataFrame([(11,12,10,11)]+prices, columns=['Open','High','Low','Close'],
                           index=pd.bdate_range('2026-01-02',periods=len(prices)+1))
        blocks=[('Swing',Block(10,8,1,0))]
        if common:
            blocks.append(('Internal',Block(10,9,1,0)))
        t={'visible':[blocks for _ in frame.index], 'lows':[list(levels)]+[[] for _ in prices],
           'breaks':breaks or {}}
        return replay('TEST',frame,t,cutoff)

    def test_no_timeout_no_duplicate_even_with_history_cutoff(self):
        rows,events=self.simulate([(10,11,9,10)]*180,cutoff='2026-07-01')
        self.assertEqual(rows[0]['days'],180)
        self.assertEqual(events,[])
        self.assertEqual(len(self.simulate([(10,11,9,10)]*20)[1]),1)

    def test_sweep_then_confirmation(self):
        rows,ev=self.simulate([(10,10,8.8,9.5),(9.5,10.5,9,10.3),(10.3,11,10,10.5)],
                              [('EQL',9)],breaks={3:'CHoCH'})
        self.assertEqual([x['signal'] for x in ev],['Swing OB回踩、扫荡完成','扫荡后反弹确认','结构转强'])
        self.assertEqual(rows[0]['state'],'结构转强')

    def test_breach_and_independent_exits(self):
        rows,ev=self.simulate([(10,10,9,9.6),(9.6,12,8,10.5)],common=True)
        self.assertEqual([r['kind'] for r in rows],['Swing'])
        self.assertEqual(next(x for x in ev if x['kind']=='Internal')['reason'],'跌破下沿')
        self.assertTrue(all('双重OB共振' in x['signal'] for x in ev))

    def test_target_and_reentry(self):
        rows,ev=self.simulate([(10,11.1,9,10.99),(11,12,10.5,11),(11,11,9,10)])
        self.assertEqual(ev[0]['reason'],'反弹达标')
        self.assertEqual(rows[0]['days'],1)
        self.assertEqual(len(ev),2)

    def test_breakdown_overrides_rally(self):
        rows,ev=self.simulate([(10,10,9,9.5),(9.5,12,7.99,12)])
        self.assertFalse(rows)
        self.assertEqual(ev[0]['reason'],'跌破下沿')

    def test_no_reclaim_no_sweep(self):
        rows,_=self.simulate([(10,10,8.5,8.9)],[('Swing Low',9)])
        self.assertEqual(rows[0]['state'],'跌破前低未收回')

    def test_dynamic_union(self):
        from ob_monitor import combined_pool, st
        pool,names=combined_pool()
        expected=set(st.load_pool()[0]) | set(st.load_pool(st.ROOT/'short_risk_pool.json')[0])
        self.assertEqual(set(pool),expected)
        self.assertEqual(len(pool),len(expected))
        self.assertTrue(all(names.get(k) for k in pool))

    def test_match_close_and_reject_mismatches(self):
        import json
        from unittest.mock import Mock, patch
        from ob_monitor import complete_close
        base=pd.DataFrame([[10,11,9,10,1000]],index=pd.to_datetime(['2026-12-30']),
                          columns=['Open','High','Low','Close','Volume'])
        q=['']*35
        q[2:6]=['000977','11','10','10']
        q[30],q[33],q[34]='20261231150800','12','9'
        raw=[dict(day='2026-12-30',close='10'),dict(day='2026-12-31',open='10',high='12',low='9',close='11',volume='1100')]
        for idx,val in [(None,None),(4,'9.5'),(30,'20261231140500'),(33,'11.9')]:
            quote=q.copy()
            if idx is not None:
                quote[idx]=val
            with patch('ob_monitor.requests.get',side_effect=[Mock(content='~'.join(quote).encode()),Mock(text='x=('+json.dumps(raw)+');')]):
                if idx is None:
                    result=complete_close('000977',base,'2026-12-31')
                    self.assertEqual(result.Close.tolist(),[10,11])
                else:
                    with self.assertRaises(ValueError):
                        complete_close('000977',base,'2026-12-31')
            self.assertEqual(len(base),1)
