from dataclasses import dataclass, field


@dataclass
class Config:
    # Twelve Data forex format: BASE/QUOTE
    symbols: list = field(default_factory=lambda: [
        "EUR/USD", "USD/JPY", "GBP/USD", "USD/CHF", "AUD/USD", "USD/CAD", "NZD/USD",
        "EUR/GBP", "EUR/JPY", "GBP/JPY", "AUD/JPY", "EUR/AUD",
    ])
    bars_bias: int = 300       # D1 candles fetched
    bars_setup: int = 600      # H4 candles fetched
    swing_bias: int = 3        # fractal strength on D1 (bars each side)
    swing_setup: int = 3       # fractal strength on H4
    ema_period: int = 50
    trend_max_age: int = 90  # D1 bars; no bias if last BOS/MSS older than this (None disables)
    atr_period: int = 14
    sweep_lookback: int = 12   # H4 bars in which a sweep counts as "recent"
    struct_lookback: int = 20  # H4 bars in which a BOS/MSS counts as "recent"
    zone_max_age: int = 60     # H4 bars an OB/FVG stays relevant
    fvg_min_atr: float = 0.25  # min FVG size as a fraction of ATR
    prox_atr: float = 0.5      # alert when price is within this many ATR of a zone
    pd_lookback: int = 50      # bars for premium/discount range
    min_sl_atr: float = 1.0
    sl_buffer_atr: float = 0.25
    min_sl_zone_mult: float = 1.5
    max_zone_atr: float = 1.5
    max_limit_atr: float = 1.5
    min_impulse_atr: float = 1.5
    min_rr: float = 2.0
    min_score: int = 9
    asia_sweep_score: int = -1
    cooldown_hours: int = 48
    state_file: str = "alert_state.json"
