# trade_titian

Forex swing-setup scanner. Fetches D1/H4 candles from Twelve Data, detects Smart Money Concepts (SMC) setups, and emails alerts via GitHub Actions. Never places trades or connects to a broker.

## Setup

1. Create a private GitHub repo.
2. Add secrets in **Settings → Secrets and variables → Actions**:
   - `TWELVEDATA_API_KEY`
   - `SMTP_USER`
   - `SMTP_PASS`
   - `MAIL_TO`
3. The scan runs hourly (Mon–Fri) via `.github/workflows/scan.yml` (or `scan.yml` at root).

## Run locally

```bash
pip install -r requirements.txt
export TWELVEDATA_API_KEY=...
export SMTP_USER=... SMTP_PASS=... MAIL_TO=...
python main.py --dry   # print instead of emailing
python main.py         # scan and email new setups
```

## Project rules

- `strategy.py` is pure: no network, no file access, no env vars.
- Closed candles only; no repainting.
- Secrets come from environment variables only — never hardcoded or logged.
