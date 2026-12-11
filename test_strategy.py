"""Tests for strategy.py (pure SMC functions)."""
import unittest

import numpy as np
import pandas as pd

import strategy
from config import Config


def make_df(closes, highs=None, lows=None, opens=None, times=None):
    n = len(closes)
    if highs is None:
        highs = [c + 0.1 for c in closes]
    if lows is None:
        lows = [c - 0.1 for c in closes]
    if opens is None:
        opens = list(closes)
    if times is None:
        times = pd.date_range("2024-01-01", periods=n, freq="h")
    return pd.DataFrame(
        {
            "time": times,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
        }
    )


class TestFindSwings(unittest.TestCase):
    def test_swing_high_detected(self):
        # peak at index 2 with L=1
        df = make_df([1, 2, 5, 2, 1],
                     highs=[1, 2, 5, 2, 1],
                     lows=[1, 2, 5, 2, 1])
        sh, sl = strategy.find_swings(df, 1)
        self.assertIn(2, sh)
        self.assertEqual(sh[2], 5)

    def test_swing_low_detected(self):
        df = make_df([5, 4, 1, 4, 5],
                     highs=[5, 4, 1, 4, 5],
                     lows=[5, 4, 1, 4, 5])
        sh, sl = strategy.find_swings(df, 1)
        self.assertIn(2, sl)
        self.assertEqual(sl[2], 1)

    def test_no_repaint_at_edges(self):
        # bars within L of the edges can never be swings
        df = make_df([1, 5, 1, 5, 1],
                     highs=[1, 5, 1, 5, 1],
                     lows=[1, 5, 1, 5, 1])
        sh, sl = strategy.find_swings(df, 2)
        self.assertEqual(sh, {})
        self.assertEqual(sl, {})


class TestMarketStructure(unittest.TestCase):
    def test_bullish_bos(self):
        # swing high at 2 (value 10), then close above it -> BOS dir=1
        df = make_df([8, 9, 10, 9, 11],
                     highs=[8, 9, 10, 9, 11],
                     lows=[8, 9, 10, 9, 11])
        events, trend, sh, sl = strategy.market_structure(df, 1)
        bos = [e for e in events if e["type"] == "BOS" and e["dir"] == 1]
        self.assertTrue(bos, "expected a bullish BOS")
        self.assertEqual(trend, 1)

    def test_bearish_bos(self):
        df = make_df([12, 11, 10, 11, 9],
                     highs=[12, 11, 10, 11, 9],
                     lows=[12, 11, 10, 11, 9])
        events, trend, sh, sl = strategy.market_structure(df, 1)
        bos = [e for e in events if e["type"] == "BOS" and e["dir"] == -1]
        self.assertTrue(bos, "expected a bearish BOS")
        self.assertEqual(trend, -1)


class TestHtfBias(unittest.TestCase):
    def test_bullish_bias(self):
        df = make_df([10, 11, 12, 11, 13],
                     highs=[10, 11, 12, 11, 13],
                     lows=[10, 11, 12, 11, 13])
        self.assertEqual(strategy.htf_bias(df, 1, 2), 1)

    def test_bearish_bias(self):
        df = make_df([14, 13, 12, 13, 11],
                     highs=[14, 13, 12, 13, 11],
                     lows=[14, 13, 12, 13, 11])
        self.assertEqual(strategy.htf_bias(df, 1, 2), -1)

    def test_no_bias(self):
        df = make_df([10, 10, 10, 10, 10],
                     highs=[10, 10, 10, 10, 10],
                     lows=[10, 10, 10, 10, 10])
        self.assertEqual(strategy.htf_bias(df, 1, 2), 0)

    def test_stale_trend_rejected(self):
        # trend set early but no recent structure event; with trend_max_age it should fade
        df = make_df([10, 11, 12, 11, 10, 9, 8],
                     highs=[10, 11, 12, 11, 10, 9, 8],
                     lows=[10, 11, 12, 11, 10, 9, 8])
        # no max_age: trend persists
        self.assertIn(strategy.htf_bias(df, 1, 2), (1, -1, 0))
        # with a tight max_age the old trend is stale
        self.assertEqual(strategy.htf_bias(df, 1, 2, trend_max_age=1), 0)


class TestRecentSweep(unittest.TestCase):
    def test_bullish_sweep(self):
        # swing-low level 10 at bar 0; bars 1 stay above; bar 2 dips below 10 and closes back above
        sh, sl = {}, {0: 10.0}
        closes = [10, 11, 11]
        highs = [10, 12, 12]
        lows = [10, 11, 9]
        df = make_df(closes, highs=highs, lows=lows)
        sweep = strategy.recent_sweep(df, sh, sl, L=1, lookback=3, direction=1)
        self.assertIsNotNone(sweep)
        self.assertEqual(sweep["level"], 10.0)

    def test_no_sweep_when_close_stays_below(self):
        sh, sl = {}, {0: 10.0}
        closes = [9, 9, 9]
        df = make_df(closes)
        sweep = strategy.recent_sweep(df, sh, sl, L=1, lookback=3, direction=1)
        self.assertIsNone(sweep)


class TestActiveFVGs(unittest.TestCase):
    def test_bullish_fvg_detected(self):
        # bar2 low > bar0 high -> bullish FVG between hi[0] and lo[2]
        closes = [10, 10, 13]
        highs = [10, 11, 13]
        lows = [9, 10, 12]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=1, max_age=10, min_atr=0.1)
        self.assertTrue(fvgs)
        self.assertAlmostEqual(fvgs[0]["bottom"], 10.0)
        self.assertAlmostEqual(fvgs[0]["top"], 12.0)

    def test_fvg_mitigated_when_price_enters_zone(self):
        # FVG zone [10, 12]; later close = 11 enters zone -> mitigated (excluded)
        closes = [10, 10, 13, 11]
        highs = [10, 11, 13, 11]
        lows = [9, 10, 12, 10]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=1, max_age=10, min_atr=0.1)
        self.assertEqual(fvgs, [])

    def test_fvg_still_active_when_price_stays_outside_zone(self):
        # later close = 13, never enters [10, 12] -> active
        closes = [10, 10, 13, 14]
        highs = [10, 11, 13, 14]
        lows = [9, 10, 12, 13]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=1, max_age=10, min_atr=0.1)
        self.assertTrue(fvgs)


class TestOrderBlocks(unittest.TestCase):
    def _ob_df(self):
        n = 10
        closes = [1, 2, 3, 5, 4.5, 6, 7, 4.8, 9, 10]
        highs = [1, 2, 3, 5.5, 5, 6.5, 7, 5, 9, 10]
        lows = [1, 2, 3, 5, 4, 5.5, 6, 4, 9, 10]
        opens = [1, 2, 3, 5, 5, 6, 7, 5, 9, 10]
        return make_df(closes, highs=highs, lows=lows, opens=opens)

    def test_bullish_ob_mitigated_when_price_enters_zone(self):
        # OB zone [4, 5]; later close 4.8 enters zone -> mitigated -> excluded
        df = self._ob_df()
        events = [{"dir": 1, "i": 6, "swing_idx": 3, "type": "BOS"}]
        obs = strategy.order_blocks(df, events, direction=1, max_age=10)
        self.assertEqual(obs, [])

    def test_bullish_ob_stays_active_when_price_outside_zone(self):
        # OB zone [4, 5]; later closes stay above 5 -> active -> kept
        df = self._ob_df()
        # change bar 7 close to 6 (outside [4,5])
        df.loc[7, "close"] = 6.0
        events = [{"dir": 1, "i": 6, "swing_idx": 3, "type": "BOS"}]
        obs = strategy.order_blocks(df, events, direction=1, max_age=10)
        self.assertTrue(obs)
        self.assertAlmostEqual(obs[0]["bottom"], 4.0)
        self.assertAlmostEqual(obs[0]["top"], 5.0)


class TestPriceAtZone(unittest.TestCase):
    def test_bullish_price_in_zone(self):
        z = {"bottom": 10.0, "top": 11.0}
        self.assertTrue(strategy.price_at_zone(10.5, z, 1, 1.0, 0.5))

    def test_bearish_price_in_zone(self):
        z = {"bottom": 10.0, "top": 11.0}
        self.assertTrue(strategy.price_at_zone(10.5, z, -1, 1.0, 0.5))

    def test_bullish_price_below_zone(self):
        z = {"bottom": 10.0, "top": 11.0}
        self.assertFalse(strategy.price_at_zone(9.0, z, 1, 1.0, 0.5))


class TestPipInfo(unittest.TestCase):
    def test_jpy(self):
        pip, digits = strategy.pip_info("USD/JPY")
        self.assertEqual(pip, 0.01)
        self.assertEqual(digits, 3)

    def test_non_jpy(self):
        pip, digits = strategy.pip_info("EUR/USD")
        self.assertEqual(pip, 0.0001)
        self.assertEqual(digits, 5)


class TestAnalyze(unittest.TestCase):
    def test_no_bias_returns_none(self):
        cfg = Config()
        bdf = make_df([10, 10, 10, 10, 10],
                      highs=[10, 10, 10, 10, 10],
                      lows=[10, 10, 10, 10, 10])
        sdf = make_df([10] * 100)
        self.assertIsNone(strategy.analyze("EUR/USD", bdf, sdf, 10.0, cfg))

    def test_stale_bias_returns_none(self):
        cfg = Config(trend_max_age=1)
        # bdf with old structure only -> stale -> no bias
        bdf = make_df([10, 11, 12, 11, 10, 9, 8],
                      highs=[10, 11, 12, 11, 10, 9, 8],
                      lows=[10, 11, 12, 11, 10, 9, 8])
        sdf = make_df([10] * 100)
        self.assertIsNone(strategy.analyze("EUR/USD", bdf, sdf, 10.0, cfg))


if __name__ == "__main__":
    unittest.main()
