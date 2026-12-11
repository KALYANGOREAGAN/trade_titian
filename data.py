"""Twelve Data provider. Returns closed candles plus the live price (forming candle's close)."""
import os
import time
from datetime import datetime, timezone, timedelta

import pandas as pd
import requests

BASE = "https://api.twelvedata.com/time_series"
INTERVALS = {"1day": timedelta(days=1), "4h": timedelta(hours=4)}
MIN_GAP = 8.0  # seconds between calls -> stays under 8 requests/minute (Basic 8 plan)
_last_call = 0.0


class DataError(Exception):
    pass


def _throttle():
    global _last_call
    wait = MIN_GAP - (time.time() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.time()


def fetch(symbol, interval, n):
    """Return (closed_candles_df, live_price). Costs 1 API credit."""
    key = os.environ.get("TWELVEDATA_API_KEY")
    if not key:
        raise DataError("TWELVEDATA_API_KEY is not set")
    params = dict(symbol=symbol, interval=interval, outputsize=n,
                  order="asc", timezone="UTC", apikey=key)
    data = None
    for attempt in range(3):
        _throttle()
        data = requests.get(BASE, params=params, timeout=30).json()
        if data.get("status") == "error":
            if data.get("code") == 429 and attempt < 2:
                time.sleep(30)  # per-minute limit hit; wait and retry
                continue
            raise DataError("%s %s: %s" % (symbol, interval, data.get("message")))
        break

    df = pd.DataFrame(data["values"]).rename(columns={"datetime": "time"})
    df["time"] = pd.to_datetime(df["time"])
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    df = df[["time", "open", "high", "low", "close"]].reset_index(drop=True)
    if len(df) < 100:
        raise DataError("%s %s: only %d candles returned" % (symbol, interval, len(df)))

    live = float(df["close"].iloc[-1])
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if df["time"].iloc[-1] + INTERVALS[interval] > now:   # last candle still forming -> drop it
        df = df.iloc[:-1].reset_index(drop=True)
    return df, live
