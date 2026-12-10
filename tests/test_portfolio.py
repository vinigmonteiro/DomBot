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

    def test_sell_stop_rebuys_only_what_available_cash_can_pay(self):
        initialize(500.0, 0.5)
        trade_id, error = open_trade({'side':'SELL','kind':'TEST_STOP','entry':0.5,
            'stop':0.55,'target':0.35,'quantity':100.0,'notional':50.0,
            'risk':5.0,'rr':3.0,'candle_time':123458})
        self.assertIsNone(error)

        # Stop a 0.55: US$50 de caixa compra somente 90.909... tokens.
        closed = close_triggered({'low':0.54,'high':0.56})
        self.assertEqual(len(closed), 1)
        item = closed[0]
        expected_rebuy = 50.0 / 0.55
        self.assertAlmostEqual(item['quantity_rebought'], expected_rebuy, places=8)
        self.assertAlmostEqual(item['quantity_not_rebought'], 100.0 - expected_rebuy, places=8)
        self.assertAlmostEqual(item['cash_used_to_close'], 50.0, places=8)
        self.assertAlmostEqual(item['pnl'], -5.0, places=8)

        after = snapshot(0.55)
        self.assertAlmostEqual(after['xhype_free'], 400.0 + expected_rebuy, places=8)
        self.assertAlmostEqual(after['cash_free'], 0.0, places=8)
        self.assertGreaterEqual(after['xhype_free'], 0.0)
        self.assertGreaterEqual(after['cash_free'], 0.0)
        with _db() as db:
            row = db.execute('SELECT status, quantity_rebought, quantity_not_rebought, cash_used_to_close FROM paper_trades WHERE id=?', (trade_id,)).fetchone()
        self.assertEqual(row['status'], 'CLOSED')
        self.assertAlmostEqual(row['quantity_rebought'], expected_rebuy, places=8)
        self.assertAlmostEqual(row['quantity_not_rebought'], 100.0 - expected_rebuy, places=8)

    def test_sell_stop_does_not_sell_extra_inventory_to_fund_rebuy(self):
        initialize(500.0, 0.5)
        _, error = open_trade({'side':'SELL','kind':'TEST_STOP','entry':0.5,
            'stop':0.55,'target':0.35,'quantity':100.0,'notional':50.0,
            'risk':5.0,'rr':3.0,'candle_time':123459})
        self.assertIsNone(error)
        close_triggered({'low':0.54,'high':0.56})
        after = snapshot(0.55)
        # O inventário livre inicial após a venda é 400; só entram tokens
        # comprados com os US$50 recebidos. Nenhum token extra é vendido.
        self.assertAlmostEqual(after['xhype_free'], 400.0 + 50.0/0.55, places=8)
        self.assertAlmostEqual(after['cash_free'], 0.0, places=8)

if __name__ == '__main__':
    unittest.main()
