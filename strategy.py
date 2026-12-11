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
        if len(later) and ((direction == 1 and later.min() <= top) or
                           (direction == -1 and later.max() >= bottom)):
            continue
        out.append(dict(kind="FVG", bottom=bottom, top=top, i=i))
    return out


def order_blocks(df, events, direction, max_age):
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
        if len(later) and ((direction == 1 and later.min() <= top) or
                           (direction == -1 and later.max() >= bottom)):
            continue
        out.append(dict(kind="OB", bottom=bottom, top=top, i=c, event=ev["type"]))
    return out


def price_at_zone(price, z, direction, atr_now, prox):
    if direction == 1:
        return z["bottom"] <= price <= z["top"] + prox * atr_now
    return z["bottom"] - prox * atr_now <= price <= z["top"]


def pip_info(symbol):
    """(pip size, price decimals) for standard forex symbols like EUR/USD."""
    parts = symbol.split("/")
    quote = parts[1] if len(parts) > 1 else symbol[-3:]
    if quote == "JPY":
        return 0.01, 3
    return 0.0001, 5


# ============================== ANALYSIS ============================ #
def analyze(symbol, bdf, sdf, price, cfg, diagnostics=None):
    d = htf_bias(bdf, cfg.swing_bias, cfg.ema_period, cfg.trend_max_age)
    if d == 0:
        if diagnostics is not None:
            diagnostics["reason"] = "no D1 bias (structure flat or stale)"
        return None

    n = len(sdf)
    a = atr(sdf, cfg.atr_period)
    atr_now = a.iloc[-1]
    events, _, sh, sl = market_structure(sdf, cfg.swing_setup)

    sweep = recent_sweep(sdf, sh, sl, cfg.swing_setup, cfg.sweep_lookback, d)
    shifts = [e for e in events if e["dir"] == d and e["i"] >= n - cfg.struct_lookback]
    if sweep:
        shifts = [e for e in shifts if e["i"] >= sweep["i"]]

    zones = order_blocks(sdf, events, d, cfg.zone_max_age) + \
        active_fvgs(sdf, a, d, cfg.zone_max_age, cfg.fvg_min_atr)
    near = [z for z in zones if price_at_zone(price, z, d, atr_now, cfg.prox_atr)]
    if not near:
        if diagnostics is not None:
            diagnostics["reason"] = "price not near any unmitigated zone"
        return None
    near.sort(key=lambda z: (z["kind"] != "OB", -z["i"]))
    zone = near[0]
    confluence = len({z["kind"] for z in near}) > 1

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
    score += 2
    reasons.append("Price at unmitigated H4 %s%s" % (zone["kind"], " (OB+FVG confluence)" if confluence else ""))
    if pd_ok:
        score += 1
        reasons.append("In %s of the %d-bar range" % ("discount" if d == 1 else "premium", cfg.pd_lookback))
    if score < cfg.min_score:
        if diagnostics is not None:
            diagnostics["reason"] = "score %d < min_score %d" % (score, cfg.min_score)
        return None

    mid = (zone["top"] + zone["bottom"]) / 2
    entry = min(price, mid) if d == 1 else max(price, mid)
    buf = cfg.sl_buffer_atr * atr_now
    if d == 1:
        sl_p = min(zone["bottom"], sweep["extreme"] if sweep else zone["bottom"]) - buf
    else:
        sl_p = max(zone["top"], sweep["extreme"] if sweep else zone["top"]) + buf
    risk = abs(entry - sl_p)
    if risk <= 0:
        if diagnostics is not None:
            diagnostics["reason"] = "zero risk"
        return None

    _, _, bsh, bsl = market_structure(bdf, cfg.swing_bias)
    if d == 1:
        targets = sorted(v for v in list(sh.values()) + list(bsh.values()) if v > entry)
    else:
        targets = sorted((v for v in list(sl.values()) + list(bsl.values()) if v < entry), reverse=True)
    tp = next((t for t in targets if abs(t - entry) / risk >= cfg.min_rr), None)
    if tp is None:
        if diagnostics is not None:
            diagnostics["reason"] = "no TP meeting min_rr %.1f" % cfg.min_rr
        return None

    pip, digits = pip_info(symbol)
    return dict(symbol=symbol, direction="BUY" if d == 1 else "SELL", score=score, reasons=reasons,
                price=price, entry=entry, sl=sl_p, tp=tp, rr=abs(tp - entry) / risk,
                sl_pips=risk / pip, tp_pips=abs(tp - entry) / pip, zone=zone, digits=digits,
                bar_time=str(sdf["time"].iloc[-1]))
