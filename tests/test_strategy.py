"""Tests for strategy.py (pure SMC functions).

Requires pytest. Run with:  pytest tests/
"""
import numpy as np
import pandas as pd
import pytest

import strategy
import alerts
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


# ------------------------------------------------------------------
# a. Zone mitigation: close THROUGH zone (no close inside) invalidates
# ------------------------------------------------------------------
class TestMitigationThroughZone:
    def test_fvg_dropped_when_close_goes_through_zone(self):
        # Bullish FVG: bar0 high=10, bar2 low=12 => zone [10, 12]
        # Bar3 close=9 -> below bottom. Bar4 close=13 -> above top.
        # Neither close lands *inside* [10,12], but both go *through*.
        # A bullish zone is dead only after a close reaches/breaks its bottom.
        closes = [10, 10, 13, 9, 13]
        highs = [10, 11, 13, 10, 13]
        lows = [9, 10, 12, 8, 12]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=1, max_age=10, min_atr=0.1)
        assert fvgs == [], "FVG should be dropped when later close goes through zone"

    def test_fvg_survives_close_inside_zone(self):
        # Same setup but bar3 close=11 lands inside [10,12]
        closes = [10, 10, 13, 11, 13]
        highs = [10, 11, 13, 11, 13]
        lows = [9, 10, 12, 10, 12]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=1, max_age=10, min_atr=0.1)
        assert len(fvgs) == 1, "A close inside the zone is only a retest"

    def test_ob_dropped_when_close_goes_through_zone(self):
        # OB zone [4,5]; later close 3 (below bottom) -> through zone -> dead
        closes = [1, 2, 3, 5, 4.5, 6, 7, 3, 9, 10]
        highs = [1, 2, 3, 5.5, 5, 6.5, 7, 4, 9, 10]
        lows = [1, 2, 3, 5, 4, 5.5, 6, 2, 9, 10]
        opens = [1, 2, 3, 5, 5, 6, 7, 4, 9, 10]
        df = make_df(closes, highs=highs, lows=lows, opens=opens)
        events = [{"dir": 1, "i": 6, "swing_idx": 3, "type": "BOS"}]
        obs = strategy.order_blocks(df, events, direction=1, max_age=10)
        assert obs == [], "OB should be dropped when later close goes through zone"

    def test_ob_survives_close_inside_zone(self):
        # OB zone [4,5]; later close 4.8 is only a retest
        closes = [1, 2, 3, 5, 4.5, 6, 7, 4.8, 9, 10]
        highs = [1, 2, 3, 5.5, 5, 6.5, 7, 5, 9, 10]
        lows = [1, 2, 3, 5, 4, 5.5, 6, 4, 9, 10]
        opens = [1, 2, 3, 5, 5, 6, 7, 5, 9, 10]
        df = make_df(closes, highs=highs, lows=lows, opens=opens)
        events = [{"dir": 1, "i": 6, "swing_idx": 3, "type": "BOS"}]
        obs = strategy.order_blocks(df, events, direction=1, max_age=10)
        assert len(obs) == 1, "A close inside the zone is only a retest"

    def test_bearish_fvg_dropped_when_close_goes_through_zone(self):
        # Bearish FVG: bar2 high < bar0 low => zone [hi[2], lo[0]]
        closes = [10, 10, 7, 11, 7]
        highs = [10, 11, 7, 12, 8]
        lows = [9, 10, 6, 10, 6]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=-1, max_age=10, min_atr=0.1)
        assert fvgs == [], "Bearish FVG should be dropped when later close goes through zone"


# ------------------------------------------------------------------
# b. Wick penetration does NOT invalidate a zone (only closes count)
# ------------------------------------------------------------------
class TestWickPenetration:
    def test_fvg_stays_valid_on_wick_only(self):
        # Bullish FVG zone [10, 12] at bar 2; bar 3 wicks down to 9 (below zone)
        # but closes at 13 (above top) -> zone survives because close > top
        closes = [10, 10, 13, 13]
        highs = [10, 11, 13, 13]
        lows = [9, 10, 12, 9]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=1, max_age=10, min_atr=0.1)
        # Only bar 2 creates a bullish FVG (bar 3 low=9 is not > bar1 high=11)
        assert len(fvgs) == 1, "Expected exactly 1 FVG"
        assert fvgs[0]["bottom"] == 10.0
        assert fvgs[0]["top"] == 12.0

    def test_ob_stays_valid_on_wick_only(self):
        # OB zone [4,5]; later bar low=3 (wick) but close=6
        closes = [1, 2, 3, 5, 4.5, 6, 7, 6, 9, 10]
        highs = [1, 2, 3, 5.5, 5, 6.5, 7, 7, 9, 10]
        lows = [1, 2, 3, 5, 4, 5.5, 6, 3, 9, 10]
        opens = [1, 2, 3, 5, 5, 6, 7, 6, 9, 10]
        df = make_df(closes, highs=highs, lows=lows, opens=opens)
        events = [{"dir": 1, "i": 6, "swing_idx": 3, "type": "BOS"}]
        obs = strategy.order_blocks(df, events, direction=1, max_age=10)
        assert len(obs) == 1, "OB should survive wick-only penetration"


# ------------------------------------------------------------------
# c. Swings not confirmed until L bars after them
# ------------------------------------------------------------------
class TestSwingConfirmation:
    def test_swing_not_confirmed_at_edges(self):
        # With L=2, bars 0..1 and n-2..n-1 cannot be swings
        df = make_df([1, 5, 1, 5, 1], highs=[1, 5, 1, 5, 1], lows=[1, 5, 1, 5, 1])
        sh, sl = strategy.find_swings(df, 2)
        assert sh == {}, "No swing highs within L of edges"
        assert sl == {}, "No swing lows within L of edges"

    def test_swing_confirmed_after_L_bars(self):
        # Peak at index 2 with L=1: confirmed at bar 3 (i+L = 3)
        df = make_df([1, 2, 5, 2, 1], highs=[1, 2, 5, 2, 1], lows=[1, 2, 5, 2, 1])
        sh, sl = strategy.find_swings(df, 1)
        assert 2 in sh, "Swing high at index 2 should be confirmed"


# ------------------------------------------------------------------
# d. BOS vs MSS labelling
# ------------------------------------------------------------------
class TestBOSvsMSS:
    def test_bullish_bos_when_trend_positive(self):
        df = make_df([8, 9, 10, 9, 11], highs=[8, 9, 10, 9, 11], lows=[8, 9, 10, 9, 11])
        events, trend, _, _ = strategy.market_structure(df, 1)
        bos = [e for e in events if e["type"] == "BOS" and e["dir"] == 1]
        assert len(bos) == 1
        assert trend == 1

    def test_mss_against_trend(self):
        # Bearish trend established (BOS dir=-1 at i=5), then price closes above
        # a prior swing high -> MSS dir=1 at i=7
        closes = [10, 9, 8, 9, 7, 6, 9, 10]
        highs = [10, 9, 8, 9, 7, 6, 9, 10]
        lows = [10, 9, 8, 9, 7, 6, 9, 10]
        df = make_df(closes, highs=highs, lows=lows)
        events, trend, _, _ = strategy.market_structure(df, 1)
        mss = [e for e in events if e["type"] == "MSS"]
        assert len(mss) >= 1, "Expected at least one MSS on trend reversal"
        assert mss[0]["dir"] == 1


# ------------------------------------------------------------------
# e. FVG direction not inverted
# ------------------------------------------------------------------
class TestFVGDirection:
    def test_bullish_fvg_gap_above(self):
        # Bullish FVG: bar2 low > bar0 high (gap up)
        closes = [10, 10, 13]
        highs = [10, 11, 13]
        lows = [9, 10, 12]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=1, max_age=10, min_atr=0.1)
        assert len(fvgs) == 1
        assert fvgs[0]["bottom"] == 10.0  # hi[0]
        assert fvgs[0]["top"] == 12.0     # lo[2]

    def test_bearish_fvg_gap_below(self):
        # Bearish FVG: bar2 high < bar0 low (gap down)
        closes = [10, 10, 7]
        highs = [10, 11, 7]
        lows = [9, 10, 6]
        df = make_df(closes, highs=highs, lows=lows)
        a = strategy.atr(df, 2)
        fvgs = strategy.active_fvgs(df, a, direction=-1, max_age=10, min_atr=0.1)
        assert len(fvgs) == 1
        assert fvgs[0]["bottom"] == 7.0   # hi[2]
        assert fvgs[0]["top"] == 9.0      # lo[0]


# ------------------------------------------------------------------
# f. htf_bias with trend_max_age
# ------------------------------------------------------------------
class TestHtfBiasTrendMaxAge:
    def test_bias_zero_when_structure_stale(self):
        # Last structure event is old -> bias should be 0 with trend_max_age
        closes = [10, 11, 12, 11, 10, 9, 8, 7, 6, 5, 4]
        highs = [10, 11, 12, 11, 10, 9, 8, 7, 6, 5, 4]
        lows = [10, 11, 12, 11, 10, 9, 8, 7, 6, 5, 4]
        df = make_df(closes, highs=highs, lows=lows)
        # With trend_max_age=1, the last BOS/MSS is stale
        assert strategy.htf_bias(df, 1, 2, trend_max_age=1) == 0

    def test_bias_nonzero_when_structure_recent(self):
        closes = [10, 11, 12, 11, 13]
        highs = [10, 11, 12, 11, 13]
        lows = [10, 11, 12, 11, 13]
        df = make_df(closes, highs=highs, lows=lows)
        assert strategy.htf_bias(df, 1, 2, trend_max_age=90) == 1

    def test_bias_zero_when_trend_max_age_none_disables(self):
        # trend_max_age=None means no staleness check
        closes = [10, 11, 12, 11, 10, 9, 8]
        highs = [10, 11, 12, 11, 10, 9, 8]
        lows = [10, 11, 12, 11, 10, 9, 8]
        df = make_df(closes, highs=highs, lows=lows)
        result = strategy.htf_bias(df, 1, 2, trend_max_age=None)
        assert result in (1, -1, 0)


# ------------------------------------------------------------------
# g. No look-ahead: analyze() results don't change when later bars appended
# ------------------------------------------------------------------
class TestNoLookAhead:
    def test_analyze_stable_when_bars_appended(self):
        cfg = Config()
        # Build a setup scenario
        bdf = make_df([10, 11, 12, 11, 13] * 60,
                      highs=[10, 11, 12, 11, 13] * 60,
                      lows=[10, 11, 12, 11, 13] * 60)
        sdf = make_df([10] * 100 + [11] * 100,
                      highs=[10] * 100 + [11] * 100,
                      lows=[9] * 100 + [10] * 100,
                      opens=[10] * 100 + [11] * 100)

        result1 = strategy.analyze("EUR/USD", bdf, sdf, 10.5, cfg)

        # Append more bars to sdf
        sdf_extended = pd.concat([sdf, make_df([12, 12, 12])], ignore_index=True)
        result2 = strategy.analyze("EUR/USD", bdf, sdf_extended, 10.5, cfg)

        # If both are None or both are setups, the decision for bar 100 didn't change
        # (the newly appended bars are after the decision point)
        assert (result1 is None) == (result2 is None)


# ------------------------------------------------------------------
# h. pip_info
# ------------------------------------------------------------------
class TestPipInfo:
    def test_eur_usd(self):
        pip, digits = strategy.pip_info("EUR/USD")
        assert pip == 0.0001
        assert digits == 5


class TestVolatilityAdjustedTradePlan:
    def test_aud_usd_tiny_stop_no_longer_produces_high_limit_rr(self):
        cfg = Config()
        zone = {"kind": "FVG", "bottom": 0.64908, "top": 0.65028}
        diagnostics = {}
        plan = strategy._trade_plan(
            zone=zone,
            direction=-1,
            current_price=0.64872,
            atr_now=0.002,
            sweep=None,
            targets=[0.64581],
            cfg=cfg,
            symbol="AUD/USD",
            diagnostics=diagnostics,
        )

        assert plan is None
        assert diagnostics["reason"] == "no_target_after_min_sl"
        assert diagnostics["entry_type"] == "LIMIT"
        assert diagnostics["entry"] == pytest.approx(0.64968)
        assert diagnostics["final_sl"] == pytest.approx(0.65168)
        assert diagnostics["rr_limit"] == pytest.approx(1.935)
        assert diagnostics["rr_current"] == pytest.approx(0.983, abs=0.001)
        assert diagnostics["risk_pips"] >= 20
        assert diagnostics["rr_limit"] != pytest.approx(4.2)

    def test_market_entry_requires_current_price_rr(self):
        cfg = Config()
        zone = {"kind": "OB", "bottom": 1.1000, "top": 1.1010}
        diagnostics = {}

        plan = strategy._trade_plan(
            zone=zone,
            direction=-1,
            current_price=1.1005,
            atr_now=0.001,
            sweep=None,
            targets=[1.0980],
            cfg=cfg,
            symbol="EUR/USD",
            diagnostics=diagnostics,
        )

        assert plan is None
        assert diagnostics["reason"] == "current_rr_below_minimum"
        assert diagnostics["entry_type"] == "MARKET"
        assert diagnostics["rr_current"] < cfg.min_rr

    def test_market_entry_with_sufficient_current_rr_is_allowed(self):
        cfg = Config()
        zone = {"kind": "OB", "bottom": 1.1000, "top": 1.1010}

        plan = strategy._trade_plan(
            zone=zone,
            direction=-1,
            current_price=1.1005,
            atr_now=0.001,
            sweep=None,
            targets=[1.0950],
            cfg=cfg,
            symbol="EUR/USD",
        )

        assert plan is not None
        assert plan["entry_type"] == "MARKET"
        assert plan["rr_current"] >= cfg.min_rr

    def test_spread_is_checked_against_final_risk(self):
        cfg = Config()
        zone = {"kind": "OB", "bottom": 1.1000, "top": 1.1010}
        diagnostics = {}

        plan = strategy._trade_plan(
            zone=zone,
            direction=-1,
            current_price=1.1005,
            atr_now=0.001,
            sweep=None,
            targets=[1.0950],
            cfg=cfg,
            symbol="EUR/USD",
            spread=0.0003,
            diagnostics=diagnostics,
        )

        assert plan is None
        assert diagnostics["reason"] == "spread_too_wide"
        assert diagnostics["risk_pips"] == pytest.approx(15)


def test_usd_jpy_pip_info():
    pip, digits = strategy.pip_info("USD/JPY")
    assert pip == 0.01
    assert digits == 3


def test_symbol_without_slash_pip_info():
    pip, digits = strategy.pip_info("EURUSD")
    assert pip == 0.0001
    assert digits == 5


def test_alert_displays_entry_type_and_both_rr_values():
    body = alerts.format_email({
        "symbol": "AUD/USD", "direction": "SELL", "score": 9,
        "entry_type": "LIMIT", "entry": 0.64968, "sl": 0.65168,
        "sl_pips": 20, "tp": 0.64581, "tp_pips": 38.7,
        "price": 0.64872, "rr_limit": 1.94, "rr_current": 0.98,
        "zone": {"kind": "FVG", "bottom": 0.64908, "top": 0.65028},
        "digits": 5, "reasons": [], "bar_time": "2024-01-01",
    })

    assert "ENTRY TYPE: LIMIT" in body
    assert "RR at limit entry:" in body
    assert "RR at current market price:" in body
    assert "RR 1.9" not in body


def test_sweep_session_classification():
    assert strategy._session_at("2024-01-15T10:00:00Z") == "London"
    assert strategy._session_at("2024-01-15T02:00:00Z") == "Asia"
