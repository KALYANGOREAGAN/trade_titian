"""
SMC swing setup scanner (Twelve Data). Sends email alerts; never trades.

  python main.py --dry     # scan once, print instead of emailing
  python main.py           # scan once, email new setups
"""
import argparse
import logging
from datetime import datetime, timezone

import alerts
import data
import strategy
from config import Config


def scan(cfg, dry):
    state = alerts.load_state(cfg.state_file)
    now = datetime.now(timezone.utc)
    ttl = cfg.cooldown_hours * 3600
    found = 0
    for sym in cfg.symbols:
        try:
            bdf, _ = data.fetch(sym, "1day", cfg.bars_bias)
            sdf, live = data.fetch(sym, "4h", cfg.bars_setup)
            # Per-pair D1 bias for logging (no side effects)
            bias = strategy.htf_bias(bdf, cfg.swing_bias, cfg.ema_period, cfg.trend_max_age)
            bias_tag = "BULL" if bias == 1 else ("BEAR" if bias == -1 else "NONE")
            diagnostics = {}
            s = strategy.analyze(sym, bdf, sdf, live, cfg, diagnostics=diagnostics)
        except data.DataError as e:
            logging.error("%s: %s", sym, e)
            continue
        except Exception:
            logging.exception("%s: analysis failed", sym)
            continue
        if not s:
            logging.info("%s: no setup (D1 bias=%s, reason=%s, details=%s)",
                         sym, bias_tag, diagnostics.get("reason"),
                         {k: v for k, v in diagnostics.items() if k != "reason"})
            continue
        logging.info(
            "%s %s entry_type=%s entry=%s current_price=%s final_sl=%s "
            "risk_pips=%.1f tp=%s rr_limit=%.2f rr_current=%.2f score=%d reasons=%s",
            sym, s["direction"], s["entry_type"], s["entry"], s["price"],
            s["sl"], s["sl_pips"], s["tp"], s["rr_limit"], s["rr_current"],
            s["score"], s["reasons"],
        )
        key = alerts.setup_key(s)
        last = state.get(key)
        if last and (now - datetime.fromisoformat(last)).total_seconds() < ttl:
            logging.info("%s: setup already alerted (D1 bias=%s)", sym, bias_tag)
            continue
        subject = "[SETUP] %s %s  score %d  %s RR limit %.2f / current %.2f" % (
            s["symbol"], s["direction"], s["score"], s["entry_type"],
            s["rr_limit"], s["rr_current"])
        body = alerts.format_email(s)
        if dry:
            print("\n" + subject + "\n" + body + "\n")
        else:
            try:
                alerts.send_email(subject, body)
                logging.info("%s: email sent (D1 bias=%s)", sym, bias_tag)
            except Exception:
                logging.exception("%s: email failed", sym)
                continue
        state[key] = now.isoformat()
        found += 1
    state = {k: v for k, v in state.items()
             if (now - datetime.fromisoformat(v)).total_seconds() < ttl * 3}
    alerts.save_state(cfg.state_file, state)
    logging.info("scan done: %d new setup(s), ~%d API credits used", found, len(cfg.symbols) * 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="print instead of emailing")
    args = ap.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler("scan.log"),
            logging.StreamHandler(),
        ],
    )
    scan(Config(), args.dry)


if __name__ == "__main__":
    main()
