import tempfile
import unittest
from pathlib import Path
from app.config import settings
from app.paper_portfolio import initialize, snapshot, open_trade, update_trailing_stops, close_triggered

class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.old_path = settings.db_path
        object.__setattr__(settings, 'db_path', str(Path(tempfile.mkdtemp())/'paper.sqlite'))

    def tearDown(self):
        object.__setattr__(settings, 'db_path', self.old_path)

    def test_sell_rebuy_and_trailing_stop_preserve_nonnegative_balances(self):
        initialize(500.0, 0.5)
        trade_id, error = open_trade({'side':'SELL','kind':'TEST','entry':0.5,
            'stop':0.55,'target':0.35,'quantity':100.0,'notional':50.0,
            'risk':5.0,'rr':3.0,'candle_time':123456})
        self.assertIsNone(error)
        self.assertIsNotNone(trade_id)
        after_sell = snapshot(0.5)
        self.assertAlmostEqual(after_sell['xhype_free'], 400.0)
        self.assertAlmostEqual(after_sell['cash_free'], 50.0)
        changed = update_trailing_stops({'close':0.35}, 0.02)
        self.assertEqual(len(changed), 1)
        closed = close_triggered({'low':0.30,'high':0.40})
        self.assertEqual(len(closed), 1)
        after_close = snapshot(0.35)
        self.assertGreaterEqual(after_close['xhype_free'], 0)
        self.assertGreaterEqual(after_close['cash_free'], 0)
        self.assertAlmostEqual(after_close['xhype_free'], 500.0)

if __name__ == '__main__':
    unittest.main()
