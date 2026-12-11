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


    def test_backtest_brackets_use_10_atr_stop_and_3_atr_target(self):
        from app.backtest import _apply_backtest_brackets
        from app.config import settings
        atr = 0.01
        sell = _apply_backtest_brackets({"side": "SELL", "entry": 1.0, "quantity": 2.0}, atr)
        self.assertAlmostEqual(sell["stop"], 1.0 + 10 * atr)
        self.assertAlmostEqual(sell["target"], 1.0 - 3 * atr)
        self.assertAlmostEqual(sell["rr"], 0.3)
        self.assertAlmostEqual(sell["risk"], 2.0 * 10 * atr)
        buy = _apply_backtest_brackets({"side": "BUY", "entry": 1.0, "quantity": 2.0}, atr)
        self.assertAlmostEqual(buy["stop"], 1.0 - 10 * atr)
        self.assertAlmostEqual(buy["target"], 1.0 + 3 * atr)
