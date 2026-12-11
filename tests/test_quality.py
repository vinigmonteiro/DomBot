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
            {"available": True, "trend":"ALTA", "xhype_trend":"ALTA", "rsi":58,
             "volume_ratio":1.7, "breakout_up":True, "volume_confirmed":True,
             "correlations":{"15m":{"correlation":0.7,"beta":2.2,"samples":100}}},
            {"kind":"BREAKOUT"})
        self.assertEqual(score, 100)
        self.assertEqual(sum(parts.values()), 100)
        self.assertEqual(sum(v for k, v in parts.items() if k.startswith("HYPE Spot")), 60)
        self.assertEqual(sum(v for k, v in parts.items() if k.startswith("xHYPE") or k == "Volatilidade xHYPE" or k == "Relação HYPE/xHYPE"), 40)

    def test_hype_spot_has_60_percent_weight(self):
        score, parts = confirmation_score(
            {"trend":"ALTA", "rsi":58, "volume_ratio":1.7, "atr_pct":1.0},
            {"available":True, "trend":"ALTA", "xhype_trend":"ALTA", "rsi":58,
             "volume_ratio":1.7, "breakout_up":True, "volume_confirmed":True,
             "correlations":{"15m":{"correlation":0.7,"beta":2.2,"samples":100}}},
            {"kind":"BREAKOUT"})
        self.assertEqual(sum(v for k, v in parts.items() if k.startswith("HYPE Spot")), 60)
        self.assertEqual(score, 100)

    def test_missing_hype_context_does_not_invent_hype_points(self):
        score, parts = confirmation_score(
            {"trend":"ALTA", "rsi":58, "volume_ratio":1.7, "atr_pct":1.0},
            {"available":False}, {"kind":"BREAKOUT"})
        self.assertEqual(sum(v for k, v in parts.items() if k.startswith("HYPE Spot")), 0)
        self.assertLess(score, 65)


    def test_sell_strategy_uses_10_atr_stop_and_3_atr_target(self):
        from app.strategy import evaluate_sell
        candles = []
        for i in range(80):
            close = 1.0 - i * 0.001
            candles.append({"time": i * 900, "open": close + 0.0005, "high": close + 0.001,
                            "low": close - 0.001, "close": close, "volume": 100.0})
        last = candles[-1]
        last["close"] = min(c["low"] for c in candles[-21:-1]) - 0.01
        last["open"] = last["close"] + 0.002
        last["high"] = last["open"]
        last["low"] = last["close"] - 0.002
        last["volume"] = 300.0
        signal, diag = evaluate_sell(candles + [dict(last, time=80*900)])
        self.assertIsNotNone(signal, diag)
        atr = diag["atr"]
        self.assertAlmostEqual(signal["stop"] - signal["entry"], 10 * atr, places=8)
        self.assertAlmostEqual(signal["entry"] - signal["target"], 3 * atr, places=8)
        self.assertAlmostEqual(signal["rr"], 0.3, places=6)

if __name__ == "__main__":
    unittest.main()
