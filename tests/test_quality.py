import unittest
from datetime import datetime, timezone
from app.quality import adaptive_risk, confirmation_score, validate_candles

class QualityTests(unittest.TestCase):
    def candles(self, n=60):
        now = int(datetime.now(timezone.utc).timestamp())
        start = now - (n-1)*900
        rows = []
        for i in range(n):
            p = 1 + i*0.001
            rows.append({"time": start+i*900, "open": p, "high": p*1.01,
                         "low": p*0.99, "close": p, "volume": 100+i})
        return rows

    def test_valid_candles(self):
        result = validate_candles(self.candles(), "xHYPE")
        self.assertTrue(result["ok"])
        self.assertFalse(result["buy_blocked"])

    def test_zero_volume_blocks_buys(self):
        rows = self.candles()
        rows[-2]["volume"] = 0
        result = validate_candles(rows, "xHYPE")
        self.assertTrue(result["ok"])
        self.assertTrue(result["buy_blocked"])

    def test_risk_tiers(self):
        self.assertEqual(adaptive_risk(1.0)[0], 1.0)
        self.assertEqual(adaptive_risk(2.0)[0], 0.7)
        self.assertEqual(adaptive_risk(4.0)[0], 0.4)
        self.assertEqual(adaptive_risk(5.0)[0], 0.0)

    def test_score_max_100(self):
        score, parts = confirmation_score(
            {"trend":"ALTA", "rsi":58, "volume_ratio":1.7, "atr_pct":1.0},
            {"trend":"ALTA", "xhype_trend":"ALTA", "correlations":{"15m":{"correlation":0.7,"beta":2.2}}},
            {"kind":"BREAKOUT"})
        self.assertEqual(score, 100)
        self.assertEqual(sum(parts.values()), 100)

if __name__ == "__main__":
    unittest.main()
