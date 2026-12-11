# trade_titian

Forex swing-setup scanner. Fetches D1/H4 candles from Twelve Data, detects Smart Money Concepts (SMC) setups, and emails alerts via GitHub Actions. Never places trades or connects to a broker.

## How it works

1. **Data fetch** (`data.py`): pulls closed D1 and H4 candles from Twelve Data (8s throttle, 1 credit per request).
2. **SMC detection** (`strategy.py`): pure pandas/numpy functions — fractal swings, market structure (BOS/MSS), HTF bias (structure + EMA), liquidity sweeps, unmitigated order blocks and fair value gaps.
3. **Scoring** (`strategy.py:analyze`): each setup is scored 0–10. Alerts fire only when score >= `min_score` (default 8) and risk/reward >= `min_rr` (default 2.0).
4. **Alerts** (`alerts.py`): formatted email sent via SMTP_SSL. Deduplicated via `alert_state.json` (48h cooldown per setup).
5. **Scheduler** (`.github/workflows/scan.yml`): hourly (Mon–Fri) on GitHub Actions.

## Zone invalidation (first-touch rule)

A zone (order block or FVG) is considered **mitigated** — and therefore no longer tradable — when a later candle **closes** at or through the zone:

- **Bullish zone** [bottom, top]: dead if any later close <= top.
- **Bearish zone** [bottom, top]: dead if any later close >= bottom.

Wick penetration alone does **not** invalidate a zone; only closes count.

## Setup

1. Create a **private** GitHub repo.
2. Add secrets in **Settings → Secrets and variables → Actions**:
   - `TWELVEDATA_API_KEY`
   - `SMTP_USER`
   - `SMTP_PASS` (use an app password, not your login password)
   - `MAIL_TO`
3. Push the code. GitHub Actions runs the scan automatically.

## Run locally

```bash
pip install -r requirements.txt
export TWELVEDATA_API_KEY=...
export SMTP_USER=... SMTP_PASS=... MAIL_TO=...
python main.py --dry   # print alerts instead of emailing
python main.py         # scan and email new setups
```

For development tests:

```bash
pip install -r requirements-dev.txt
pytest tests/
```

## Project rules

- `strategy.py` is pure: no network, no file access, no env vars. Input is DataFrames, output is dicts.
- Closed candles only; no repainting. A swing is only known after its confirmation bars close.
- Secrets come from environment variables only — never hardcoded or logged.
- Twelve Data: 800 credits/day, 8 requests/minute. The 8-second throttle is enforced in `data.py`.
- With 12 pairs at hourly cadence: ~576 credits/day (under the 800 limit).

## Config table

| Setting | Default | Description |
|---|---|---|
| `symbols` | 12 pairs | BASE/QUOTE forex symbols |
| `bars_bias` | 300 | D1 candles fetched for HTF bias |
| `bars_setup` | 600 | H4 candles fetched for setup detection |
| `swing_bias` | 3 | Fractal strength on D1 |
| `swing_setup` | 3 | Fractal strength on H4 |
| `ema_period` | 50 | EMA for HTF bias filter |
| `trend_max_age` | 90 | D1 bars; no bias if last BOS/MSS older than this |
| `atr_period` | 14 | ATR period |
| `sweep_lookback` | 12 | H4 bars for recent liquidity sweep |
| `struct_lookback` | 20 | H4 bars for recent BOS/MSS |
| `zone_max_age` | 60 | H4 bars an OB/FVG stays relevant |
| `fvg_min_atr` | 0.25 | Min FVG size as fraction of ATR |
| `prox_atr` | 0.5 | Alert when price within this many ATR of a zone |
| `pd_lookback` | 50 | Bars for premium/discount range |
| `sl_buffer_atr` | 0.25 | SL buffer as fraction of ATR |
| `min_rr` | 2.0 | Minimum risk/reward ratio |
| `min_score` | 8 | Minimum setup score to alert |
| `cooldown_hours` | 48 | Re-alert cooldown per setup |
| `state_file` | alert_state.json | Dedupe state file |

## File layout

```
trade_titian/
├── .github/workflows/scan.yml   # GitHub Actions schedule
├── .gitignore
├── README.md
├── requirements.txt             # runtime deps (requests, pandas, numpy)
├── requirements-dev.txt         # dev deps (pytest)
├── config.py                    # all parameters
├── data.py                      # Twelve Data fetch client
├── strategy.py                  # pure SMC detection + scoring
├── alerts.py                    # email formatting + SMTP send
├── main.py                      # scan loop orchestration
├── tests/__init__.py
├── tests/test_strategy.py       # pytest suite
└── alert_state.json             # dedupe state (created at runtime)
```
