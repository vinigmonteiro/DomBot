import tempfile
import unittest
from pathlib import Path
from app.config import settings
from app.paper_portfolio import initialize, snapshot, open_trade, update_trailing_stops, close_triggered, save_decision_context, _db

class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.old_path = settings.db_path
        object.__setattr__(settings, 'db_path', str(Path(tempfile.mkdtemp())/'paper.sqlite'))

    def tearDown(self):
        object.__setattr__(settings, 'db_path', self.old_path)

    def test_decision_context_is_added_and_persisted_without_resetting_portfolio(self):
        initialize(500.0, 0.5)
        trade_id, error = open_trade({'side':'SELL','kind':'BREAKDOWN','entry':0.5,
            'stop':0.55,'target':0.35,'quantity':100.0,'notional':50.0,
            'risk':5.0,'rr':3.0,'candle_time':123457})
        self.assertIsNone(error)
        context = {'reason':'Perda da mínima de 20 candles + volume', 'score':82.0,
                   'risk_pct_equity':0.01, 'hype_context':{'trend':'BAIXA'}}
        save_decision_context(trade_id, context)
        with _db() as db:
            row = db.execute('SELECT decision_context_json FROM paper_trades WHERE id=?', (trade_id,)).fetchone()
            self.assertIn('Perda da mínima', row['decision_context_json'])
            portfolio = db.execute('SELECT initial_xhype, xhype_free, cash_free FROM paper_portfolio WHERE id=1').fetchone()
        self.assertAlmostEqual(portfolio['initial_xhype'], 500.0)
        self.assertAlmostEqual(portfolio['xhype_free'], 400.0)
        self.assertAlmostEqual(portfolio['cash_free'], 50.0)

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
