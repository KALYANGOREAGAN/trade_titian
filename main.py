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
            s = strategy.analyze(sym, bdf, sdf, live, cfg)
        except data.DataError as e:
            logging.error("%s", e)
            continue
        except Exception:
            logging.exception("%s: analysis failed", sym)
            continue
        if not s:
            logging.info("%s: no setup", sym)
            continue
        key = alerts.setup_key(s)
        last = state.get(key)
        if last and (now - datetime.fromisoformat(last)).total_seconds() < ttl:
            logging.info("%s: setup already alerted", sym)
            continue
        subject = "[SETUP] %s %s  score %d  RR %.1f" % (s["symbol"], s["direction"], s["score"], s["rr"])
        body = alerts.format_email(s)
        if dry:
            print("\n" + subject + "\n" + body + "\n")
        else:
            try:
                alerts.send_email(subject, body)
                logging.info("%s: email sent", sym)
            except Exception:
                logging.exception("email failed")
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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    scan(Config(), args.dry)


if __name__ == "__main__":
    main()
