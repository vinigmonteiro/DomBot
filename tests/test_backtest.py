import unittest
from datetime import datetime, timezone
from app.backtest import run_backtest

class BacktestTests(unittest.TestCase):
    def test_backtest_returns_metrics_and_nonnegative_cash(self):
        now = int(datetime.now(timezone.utc).timestamp())
        x, h = [], []
        start = now - 119*900
        for i in range(120):
            t = start+i*900
            hp = 60 + i*0.01
            xp = 0.5 + i*0.0002
            x.append({'time':t,'open':xp,'high':xp*1.002,'low':xp*0.998,'close':xp,'volume':1000+i})
            h.append({'time':t,'open':hp,'high':hp*1.002,'low':hp*0.998,'close':hp,'volume':2000+i})
        result = run_backtest(x, h, initial_xhype=10, initial_cash=100)
        self.assertIn('profit_factor', result)
        self.assertGreaterEqual(result['cash'], -1e-9)
        self.assertGreaterEqual(result['xhype'], -1e-9)
        self.assertIn('max_drawdown_pct', result)

if __name__ == '__main__':
    unittest.main()

class ExpandedRangeTests(unittest.TestCase):
    def test_sell_signal_uses_three_atr_stop_and_three_to_one_target(self):
        from app.strategy import evaluate_sell
        candles = []
        now = int(datetime.now(timezone.utc).timestamp()) - 82 * 900
        for i in range(82):
            close = 0.60 - i * 0.001
            candle = {'time': now + i*900, 'open': close + 0.0002,
                      'high': close + 0.001, 'low': close - 0.001,
                      'close': close, 'volume': 1000.0}
            candles.append(candle)
        # Último candle fechado rompe a mínima anterior com volume confirmado.
        candles[-2].update({'open': 0.522, 'high': 0.523, 'low': 0.518,
                            'close': 0.519, 'volume': 2000.0})
        signal, diag = evaluate_sell(candles, stop_atr_multiple=3.0, target_rr=3.0)
        self.assertIsNotNone(signal, diag)
        atr = diag['atr']
        self.assertAlmostEqual(signal['stop'] - signal['entry'], 3.0 * atr, places=10)
        self.assertAlmostEqual(signal['entry'] - signal['target'], 9.0 * atr, places=10)

    def test_backtest_defaults_are_expanded_and_risk_is_not_fixed_capped(self):
        from app.backtest import run_backtest
        now = int(datetime.now(timezone.utc).timestamp())
        x, h = [], []
        start = now - 119*900
        for i in range(120):
            t = start+i*900
            hp = 60 + i*0.01
            xp = 0.5 + i*0.0002
            x.append({'time':t,'open':xp,'high':xp*1.002,'low':xp*0.998,'close':xp,'volume':1000+i})
            h.append({'time':t,'open':hp,'high':hp*1.002,'low':hp*0.998,'close':hp,'volume':2000+i})
        result = run_backtest(x, h, initial_xhype=10, initial_cash=100)
        self.assertEqual(result['assumptions']['stop_atr_multiple'], 3.0)
        self.assertEqual(result['assumptions']['target_rr'], 3.0)
        self.assertIsNone(result['assumptions']['risk_pct_cap'])
        self.assertEqual(result['assumptions']['max_allocation_pct'], 0.20)
