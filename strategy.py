"""SMC detection and setup scoring. Pure functions: no network, no MT5 (easy to backtest)."""
import numpy as np
import pandas as pd


# ============================ INDICATORS ============================ #
def atr(df, n=14):
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"],
                    (df["high"] - pc).abs(),
                    (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def find_swings(df, L):
    """Fractal swings. A swing at i is only known after bar i+L closes (no repainting)."""
    h, l, n = df["high"].values, df["low"].values, len(df)
    sh, sl = {}, {}
    for i in range(L, n - L):
        if h[i] > h[i - L:i].max() and h[i] >= h[i + 1:i + L + 1].max():
            sh[i] = h[i]
        if l[i] < l[i - L:i].min() and l[i] <= l[i + 1:i + L + 1].min():
            sl[i] = l[i]
    return sh, sl


def market_structure(df, L):
    """A close beyond the last confirmed swing = BOS (with trend) or MSS (against trend)."""
    sh, sl = find_swings(df, L)
    close = df["close"].values
    events, trend = [], 0
    last_h = last_l = None
    for i in range(len(df)):
        j = i - L
        if j in sh:
            last_h = (j, sh[j])
        if j in sl:
            last_l = (j, sl[j])
        c = close[i]
        if last_h and c > last_h[1]:
            events.append(dict(i=i, type="BOS" if trend >= 0 else "MSS", dir=1,
                               level=last_h[1], swing_idx=last_h[0]))
            trend, last_h = 1, None
        elif last_l and c < last_l[1]:
            events.append(dict(i=i, type="BOS" if trend <= 0 else "MSS", dir=-1,
                               level=last_l[1], swing_idx=last_l[0]))
            trend, last_l = -1, None
    return events, trend, sh, sl


def htf_bias(df, L, ema_period, trend_max_age=None):
    events, trend, _, _ = market_structure(df, L)
    if trend != 0 and trend_max_age is not None and events:
        if len(df) - 1 - events[-1]["i"] > trend_max_age:
            return 0
    ema = df["close"].ewm(span=ema_period, adjust=False).mean().iloc[-1]
    c = df["close"].iloc[-1]
    if trend == 1 and c > ema:
        return 1
    if trend == -1 and c < ema:
        return -1
    return 0


# ============================ SMC PIECES ============================ #
def recent_sweep(df, sh, sl, L, lookback, direction):
    lo, hi, cl = df["low"].values, df["high"].values, df["close"].values
    pool = sl if direction == 1 else sh
    best = None
    for i in range(len(df) - lookback, len(df)):
        for k, lvl in pool.items():
            if k + L >= i:
                continue
            if direction == 1:
                ok = lo[i] < lvl < cl[i] and lo[k + 1:i].min() > lvl
                ext = lo[i]
            else:
                ok = hi[i] > lvl > cl[i] and hi[k + 1:i].max() < lvl
                ext = hi[i]
            if ok and (best is None or i >= best["i"]):
                best = dict(i=i, level=lvl, extreme=ext)
    return best


def active_fvgs(df, a, direction, max_age, min_atr):
    hi, lo, cl = df["high"].values, df["low"].values, df["close"].values
    n, out = len(df), []
    for i in range(max(2, n - max_age), n):
        if direction == 1 and lo[i] > hi[i - 2]:
            bottom, top = hi[i - 2], lo[i]
        elif direction == -1 and hi[i] < lo[i - 2]:
            bottom, top = hi[i], lo[i - 2]
        else:
            continue
        if top - bottom < min_atr * a.iloc[i]:
            continue
        later = cl[i + 1:]
        if len(later) and ((direction == 1 and later.min() <= bottom) or
                           (direction == -1 and later.max() >= top)):
            continue
        edge = bottom if direction == 1 else top
        impulse_atr = direction * (cl[i] - edge) / a.iloc[i]
        out.append(dict(kind="FVG", bottom=bottom, top=top, i=i,
                        impulse_atr=impulse_atr))
    return out


def order_blocks(df, events, direction, max_age, atr_values=None):
    op, cl = df["open"].values, df["close"].values
    hi, lo, n = df["high"].values, df["low"].values, len(df)
    out = []
    for ev in events:
        if ev["dir"] != direction or ev["i"] < n - max_age:
            continue
        a, b = ev["swing_idx"], ev["i"]
        if direction == 1:
            m = a + int(np.argmin(lo[a:b + 1]))
            cands = [c for c in range(m, max(a - 1, m - 6), -1) if cl[c] < op[c]]
        else:
            m = a + int(np.argmax(hi[a:b + 1]))
            cands = [c for c in range(m, max(a - 1, m - 6), -1) if cl[c] > op[c]]
        if not cands:
            continue
        c = cands[0]
        bottom, top = lo[c], hi[c]
        later = cl[b + 1:]
        if len(later) and ((direction == 1 and later.min() <= bottom) or
                           (direction == -1 and later.max() >= top)):
            continue
        edge = top if direction == 1 else bottom
        atr_at_break = (atr_values.iloc[b] if atr_values is not None
                        else atr(df).iloc[b])
        impulse_atr = direction * (cl[b] - edge) / max(
            atr_at_break, np.finfo(float).eps)
        out.append(dict(kind="OB", bottom=bottom, top=top, i=c, event=ev["type"],
                        impulse_atr=impulse_atr))
    return out


def price_at_zone(price, z, direction, atr_now, prox):
    mid = (z["top"] + z["bottom"]) / 2
    return z["bottom"] <= price <= z["top"] or abs(price - mid) <= prox * atr_now


def pip_info(symbol):
    """(pip size, price decimals) for standard forex symbols like EUR/USD."""
    parts = symbol.split("/")
    quote = parts[1] if len(parts) > 1 else symbol[-3:]
    if quote == "JPY":
        return 0.01, 3
    return 0.0001, 5


def _session_at(timestamp):
    """Return the market session at a candle timestamp, accounting for DST."""
    stamp = pd.Timestamp(timestamp)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")
    hour = stamp.hour
    london_hour = stamp.tz_convert("Europe/London").hour
    new_york_hour = stamp.tz_convert("America/New_York").hour
    if 8 <= london_hour < 17:
        return "London"
    if 8 <= new_york_hour < 17:
        return "New York"
    if 0 <= hour < 8:
        return "Asia"
    return "Off-hours"


def _trade_plan(zone, direction, current_price, atr_now, sweep, targets, cfg,
                symbol, spread=None, diagnostics=None):
    """Build a trade only after volatility-adjusted risk and target checks."""
    def reject(reason):
        if diagnostics is not None:
            diagnostics["reason"] = reason
        return None

    mid = (zone["top"] + zone["bottom"]) / 2
    in_zone = zone["bottom"] <= current_price <= zone["top"]
    distance = abs(current_price - mid)
    if in_zone:
        entry_type, entry = "MARKET", current_price
    elif distance <= cfg.max_limit_atr * atr_now:
        entry_type, entry = "LIMIT", mid
    else:
        return reject("price_too_far_from_zone")

    zone_width = zone["top"] - zone["bottom"]
    buffer = max(cfg.sl_buffer_atr * atr_now, 0.25 * zone_width)
    sweep_extreme = sweep["extreme"] if sweep else None
    if direction == 1:
        sl_price = min(zone["bottom"], sweep_extreme if sweep else zone["bottom"]) - buffer
        min_risk = max(cfg.min_sl_atr * atr_now,
                       cfg.min_sl_zone_mult * zone_width)
        sl_price = min(sl_price, entry - min_risk)
        risk = entry - sl_price
    else:
        sl_price = max(zone["top"], sweep_extreme if sweep else zone["top"]) + buffer
        min_risk = max(cfg.min_sl_atr * atr_now,
                       cfg.min_sl_zone_mult * zone_width)
        sl_price = max(sl_price, entry + min_risk)
        risk = sl_price - entry

    pip, digits = pip_info(symbol)
    diagnostic_values = {
        "entry_type": entry_type, "entry": entry, "current_price": current_price,
        "final_sl": sl_price, "risk_pips": risk / pip,
        "rr_limit": 0.0, "rr_current": 0.0,
    }
    if diagnostics is not None:
        diagnostics.update(diagnostic_values)
    if spread is not None and spread > 0.15 * risk:
        return reject("spread_too_wide")

    directional_targets = sorted(
        (target for target in targets if
         (target > entry if direction == 1 else target < entry)),
        key=lambda target: abs(target - entry),
    )
    if not directional_targets:
        return reject("no_unswept_target")
    tp = next((target for target in directional_targets
               if abs(target - entry) / risk >= cfg.min_rr), None)
    if tp is None:
        tp = directional_targets[0]
        rr_limit = abs(tp - mid) / abs(mid - sl_price)
        current_risk = (sl_price - current_price if direction == -1
                        else current_price - sl_price)
        rr_current = (abs(tp - current_price) / current_risk
                      if current_risk > 0 else 0.0)
        if diagnostics is not None:
            diagnostics.update(rr_limit=rr_limit, rr_current=rr_current, tp=tp)
        if entry_type == "MARKET":
            return reject("current_rr_below_minimum")
        return reject("no_target_after_min_sl")

    rr_limit = abs(tp - mid) / abs(mid - sl_price)
    current_risk = (sl_price - current_price if direction == -1
                    else current_price - sl_price)
    rr_current = (abs(tp - current_price) / current_risk
                  if current_risk > 0 else 0.0)
    if diagnostics is not None:
        diagnostics.update(rr_limit=rr_limit, rr_current=rr_current, tp=tp)
    if entry_type == "MARKET" and rr_current < cfg.min_rr:
        return reject("current_rr_below_minimum")
    if entry_type == "LIMIT" and (rr_limit < cfg.min_rr or
                                  distance > cfg.max_limit_atr * atr_now):
        return reject("no_target_after_min_sl")

    return dict(entry_type=entry_type, entry=entry, sl=sl_price, tp=tp,
                risk=risk, rr_limit=rr_limit, rr_current=rr_current,
                sl_pips=risk / pip, tp_pips=abs(tp - entry) / pip,
                zone=zone, digits=digits)


def _unswept_targets(df, swings, direction, swing_length, reference):
    highs, lows = df["high"].values, df["low"].values
    result = []
    for index, value in swings.items():
        if index + swing_length >= len(df):
            continue
        if direction == 1 and value > reference:
            if np.max(highs[index + 1:]) < value:
                result.append(value)
        elif direction == -1 and value < reference:
            if np.min(lows[index + 1:]) > value:
                result.append(value)
    return result


# ============================== ANALYSIS ============================ #
def analyze(symbol, bdf, sdf, price, cfg, diagnostics=None, spread=None):
    def reject(reason):
        if diagnostics is not None:
            diagnostics["reason"] = reason
        return None

    d = htf_bias(bdf, cfg.swing_bias, cfg.ema_period, cfg.trend_max_age)
    if d == 0:
        return reject("no_d1_bias")

    n = len(sdf)
    a = atr(sdf, cfg.atr_period)
    atr_now = a.iloc[-1]
    events, _, sh, sl = market_structure(sdf, cfg.swing_setup)

    sweep = recent_sweep(sdf, sh, sl, cfg.swing_setup, cfg.sweep_lookback, d)
    shifts = [e for e in events if e["dir"] == d and e["i"] >= n - cfg.struct_lookback]
    if sweep:
        shifts = [e for e in shifts if e["i"] >= sweep["i"]]

    zones = order_blocks(sdf, events, d, cfg.zone_max_age, a) + \
        active_fvgs(sdf, a, d, cfg.zone_max_age, cfg.fvg_min_atr)
    if not zones:
        return reject("no_zones_detected")

    zones = [z for z in zones
             if z["top"] - z["bottom"] <= cfg.max_zone_atr * atr_now]
    if not zones:
        return reject("zone_too_wide")

    zones = [z for z in zones if z.get("impulse_atr", 0.0) >= cfg.min_impulse_atr]
    if not zones:
        return reject("weak_impulse")

    eligible = [z for z in zones
                if price_at_zone(price, z, d, atr_now, cfg.max_limit_atr)]
    if not eligible:
        if diagnostics is not None:
            diagnostics["related_reason"] = "zones_exist_price_not_near"
        return reject("price_too_far_from_zone")
    eligible.sort(key=lambda z: (z["kind"] != "OB", -z["i"]))
    overlap_pairs = [(ob, fvg) for ob in eligible if ob["kind"] == "OB"
                     for fvg in eligible if fvg["kind"] == "FVG"
                     and max(ob["bottom"], fvg["bottom"]) <
                     min(ob["top"], fvg["top"])]
    confluence = bool(overlap_pairs)
    if confluence:
        ob, fvg = max(overlap_pairs, key=lambda pair: (
            max(pair[0]["i"], pair[1]["i"]),
            min(pair[0]["top"], pair[1]["top"]) -
            max(pair[0]["bottom"], pair[1]["bottom"]),
        ))
        zone = max((ob, fvg), key=lambda z: z["top"] - z["bottom"])
    else:
        zone = eligible[0]

    if sweep:
        if d == -1 and sweep["extreme"] < zone["bottom"] - cfg.prox_atr * atr_now:
            return reject("irrelevant_sweep")
        if d == 1 and sweep["extreme"] > zone["top"] + cfg.prox_atr * atr_now:
            return reject("irrelevant_sweep")
    if not sweep and not confluence:
        return reject("no_sweep_or_confluence")

    w = sdf.tail(cfg.pd_lookback)
    eq = (w["high"].max() + w["low"].min()) / 2
    pd_ok = price < eq if d == 1 else price > eq

    score = 3
    reasons = ["D1 bias %s (structure + EMA%d)" % ("BULLISH" if d == 1 else "BEARISH", cfg.ema_period)]
    if sweep:
        score += 2
        reasons.append("Liquidity sweep at %.5f" % sweep["level"])
    if shifts:
        score += 2
        reasons.append("H4 %s %s" % (shifts[-1]["type"], "up" if d == 1 else "down"))
    elif sweep:
        reasons.append("No H4 BOS/MSS after sweep (score capped at 7)")
    score += 2
    reasons.append("Price at unmitigated H4 %s%s" % (zone["kind"], " (OB+FVG confluence)" if confluence else ""))
    if confluence:
        score += 1
        reasons.append("Overlapping OB+FVG confluence (+1)")
    if pd_ok:
        score += 1
        reasons.append("In %s of the %d-bar range" % ("discount" if d == 1 else "premium", cfg.pd_lookback))
    if sweep:
        session = _session_at(sdf["time"].iloc[sweep["i"]])
        if session in ("London", "New York"):
            score += 1
            reasons.append("%s sweep (+1)" % session)
        elif session == "Asia":
            score += cfg.asia_sweep_score
            reasons.append("Asia sweep (%+d)" % cfg.asia_sweep_score)
    if sweep and not shifts:
        score = min(score, 7)
    if score < cfg.min_score:
        if diagnostics is not None:
            diagnostics.update(score=score, reasons=reasons)
        return reject("below_minimum_score")

    if diagnostics is not None:
        diagnostics.update(score=score, reasons=reasons)
    _, _, bsh, bsl = market_structure(bdf, cfg.swing_bias)
    if d == 1:
        targets = (_unswept_targets(sdf, sh, d, cfg.swing_setup, zone["bottom"]) +
                   _unswept_targets(bdf, bsh, d, cfg.swing_bias, zone["bottom"]))
    else:
        targets = (_unswept_targets(sdf, sl, d, cfg.swing_setup, zone["top"]) +
                   _unswept_targets(bdf, bsl, d, cfg.swing_bias, zone["top"]))
    plan = _trade_plan(zone, d, price, atr_now, sweep, targets, cfg, symbol,
                       spread=spread, diagnostics=diagnostics)
    if plan is None:
        return None

    trade = dict(symbol=symbol, direction="BUY" if d == 1 else "SELL",
                 score=score, reasons=reasons, price=price,
                 entry_type=plan["entry_type"], entry=plan["entry"],
                 sl=plan["sl"], tp=plan["tp"],
                 rr=plan["rr_limit"] if plan["entry_type"] == "LIMIT" else plan["rr_current"],
                 rr_limit=plan["rr_limit"], rr_current=plan["rr_current"],
                 sl_pips=plan["sl_pips"], tp_pips=plan["tp_pips"],
                 zone=plan["zone"], digits=plan["digits"],
                 bar_time=str(sdf["time"].iloc[-1]))
    if diagnostics is not None:
        diagnostics.update(entry_type=trade["entry_type"], entry=trade["entry"],
                           current_price=price, final_sl=trade["sl"],
                           risk_pips=trade["sl_pips"], tp=trade["tp"],
                           rr_limit=trade["rr_limit"], rr_current=trade["rr_current"],
                           score=score, reasons=reasons)
        diagnostics.pop("reason", None)
    return trade
