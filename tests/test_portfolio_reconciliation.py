"""Regression checks for SethiPortfolio valuations. No service access."""
import copy
import unittest
from unittest.mock import patch
import pandas as pd
import sethiportfolio as sp

class JournalTest(unittest.TestCase):
    portfolio = dict(base_currency='GBP', inception_date='2026-01-02', initial_capital=1000)
    trades = [dict(instruments=dict(symbol='T', currency='USD'), trade_date='2026-01-03',
                   side='BUY', quantity=2, price=100, fees=0, fx_rate_to_base=0.75)]

    def test_legacy_projection(self):
        txn = dict(note="ALLOCATION 33175b42bc85 TARGET: test", trade_date="2026-08-18",
                   instruments=dict(symbol="META", currency="GBP"), price=543.67, quantity=27.591,
                   fees=0, currency="GBP", fx_rate_to_base=1, side="BUY")
        before = copy.deepcopy(txn)
        projected, = sp._effective_transactions([txn])
        self.assertEqual(before, txn)
        self.assertEqual(projected["instruments"]["currency"], "USD")
        self.assertEqual(projected["quantity"], 37.365439)
        self.assertAlmostEqual(sp._cash_balance(dict(initial_capital=15000), [projected]), 0, places=2)
        self.assertEqual(sp._effective_transactions([projected]), [projected])
        other = dict(txn, note='ALLOCATION 111111111111 TARGET: test')
        self.assertEqual(sp._effective_transactions([other]), [other])
        reversal = dict(txn, note='ALLOCATION-REVERSAL 123456789012 ORIGINAL 33175b42bc85 TARGET: test')
        self.assertEqual(sp._effective_transactions([txn, reversal]), [])

    def test_lookup_and_fx_cutoff(self):
        raw = dict(symbol="META",currency="GBP")
        with patch.object(sp,"_supabase_get",return_value=[raw]):
            self.assertEqual(sp._find_instrument("META")["currency"],"USD")
            self.assertEqual(raw["currency"],"GBP")
        dates = pd.to_datetime(["2026-01-05","2026-01-06"])
        data = pd.DataFrame({"T":[110,None], "USDGBP=X":[.8,.81]},index=dates)
        with patch.object(sp.yf,"download",return_value=data):
            self.assertEqual(sp._latest_market_data(["T","USDGBP=X"]),{"T":110,"USDGBP=X":.8})

    def test_weekend_order_and_attribution(self):
        dates = pd.to_datetime(["2026-01-02","2026-01-05","2026-01-06"])
        data = pd.DataFrame({'T':[100,110,120], 'USDGBP=X':[.75,.8,.8]},index=dates)
        with patch.object(sp,'_download_adjusted_close',return_value=data):
            perf = sp._performance_history(self.portfolio,self.trades,[])
            attr = sp._attribution_history(self.portfolio,self.trades)['periods']['SI']
        self.assertEqual(perf['portfolio'], [100,102.6,104.2])
        self.assertEqual(attr['ending_nav'], 1042)
        self.assertEqual(attr['reconciliation_error'],0)
        with patch.object(sp,'_latest_market_data',return_value={'T':120, 'USDGBP=X':.8}):
            self.assertEqual(sp._holdings_snapshot(self.portfolio,self.trades)['portfolio_value'],1042)

    def test_never_drop_or_backfill(self):
        dates = pd.to_datetime(["2026-01-05","2026-01-06"])
        for quotes in ({'T':[101,110]}, {'T':[101,110],'USDGBP=X':[None,.8]},
                       {'T':[None,None],'U':[100,105],'USDGBP=X':[.8,.8]}):
            with patch.object(sp,'_download_adjusted_close',return_value=pd.DataFrame(quotes,index=dates)):
                with self.assertRaises(sp.HTTPException):
                    sp._performance_history(self.portfolio,self.trades,[])
        for values in ({'T':100},{'USDGBP=X':.8},{'T':float('nan'),'USDGBP=X':.8}):
            with patch.object(sp,'_latest_market_data',return_value=values):
                with self.assertRaises(sp.HTTPException):
                    sp._holdings_snapshot(self.portfolio,self.trades)
if __name__ == '__main__':
    unittest.main()
