import os
import json
import ssl
import smtplib
from email.message import EmailMessage
from pathlib import Path


def load_state(path):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return {}


def save_state(path, state):
    Path(path).write_text(json.dumps(state, indent=2))


def setup_key(s):
    z = s["zone"]
    return "%s|%s|%s|%.5f|%.5f" % (s["symbol"], s["direction"], z["kind"], z["bottom"], z["top"])


def format_email(s):
    f = "%%.%df" % s["digits"]
    lines = [
        "%s %s  |  Score %d/12" % (s["symbol"], s["direction"], s["score"]),
        "",
        "ENTRY TYPE: " + s["entry_type"],
        "Entry:            " + f % s["entry"],
        "Stop loss:        " + f % s["sl"] + "  (%.1f pips)" % s["sl_pips"],
        "Take profit:      " + f % s["tp"] + "  (%.1f pips)" % s["tp_pips"],
        "Current price:    " + f % s["price"],
        "RR at limit entry:          %.2f" % s["rr_limit"],
        "RR at current market price: %.2f" % s["rr_current"],
        "Zone: %s  %s - %s" % (s["zone"]["kind"], f % s["zone"]["bottom"], f % s["zone"]["top"]),
        "",
        "Why:",
    ] + ["  - " + r for r in s["reasons"]] + [
        "",
        "Last closed H4 bar (UTC): " + s["bar_time"],
        "Check before trading: confirm on your chart, news calendar, correlated open trades, risk <= 1%.",
        "Data is from Twelve Data, so levels can differ slightly from your broker's chart.",
        "This is an alert, not advice.",
    ]
    return "\n".join(lines)


def send_email(subject, body):
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    user, pwd, to = os.environ["SMTP_USER"], os.environ["SMTP_PASS"], os.environ["MAIL_TO"]
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = user, to, subject
    msg.set_content(body)
    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context()) as srv:
        srv.login(user, pwd)
        srv.send_message(msg)
