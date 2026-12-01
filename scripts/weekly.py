"""Weekly report job (GitHub Actions, see .github/workflows/weekly.yml).

Runs the full Multibagger screen with the desktop app's own engine (no
window), makes the Multibagger PDF and the latest Top 20 PDF, and sends both
to Telegram and/or Gmail. Each channel is used only when its secrets are set:

  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
  GMAIL_ADDRESS, GMAIL_APP_PASSWORD, REPORT_EMAIL_TO (optional; defaults to GMAIL_ADDRESS)

Usage:  python scripts/weekly.py        (WEEKLY_MAX_TICKERS=300 for a quick trial)"""
import json
import os
import smtplib
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("STOCK_ANALYZER_CACHE", os.path.join(ROOT, "web_data"))   # before the app reads it
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from nightly import Nightly  # noqa: E402
from stock_analyzer.config import CACHE_DIR  # noqa: E402
from stock_analyzer.logsetup import log, setup_logging  # noqa: E402
from stock_analyzer.reports import generate_multibagger_pdf, top20_pdf_from_snapshot  # noqa: E402
from stock_analyzer.scan_store import load_last_scan  # noqa: E402
from stock_analyzer.ui.multibagger import MultibaggerMixin  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))


class Weekly(MultibaggerMixin, Nightly):
    """Nightly's window-free engine plus the Multibagger screen."""
    _mb_stop = False

    def _mb_ui(self, status=None, progress=None):
        if status:
            log.info(f"multibagger: {status}")


def send_telegram(token, chat_id, text, files):
    """A message, then each PDF as a document (Telegram Bot API; stdlib only)."""
    api = f"https://api.telegram.org/bot{token}"
    body = json.dumps({"chat_id": chat_id, "text": text}).encode()
    urllib.request.urlopen(urllib.request.Request(api + "/sendMessage", body,
                                                  {"Content-Type": "application/json"}), timeout=30).read()
    for path in files:
        boundary = uuid.uuid4().hex
        with open(path, "rb") as f:
            data = f.read()
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{chat_id}\r\n"
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; "
                f"filename=\"{os.path.basename(path)}\"\r\nContent-Type: application/pdf\r\n\r\n").encode() \
            + data + f"\r\n--{boundary}--\r\n".encode()
        urllib.request.urlopen(urllib.request.Request(
            api + "/sendDocument", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}),
            timeout=120).read()


def send_gmail(address, app_password, to, subject, text, files):
    """One email with the PDFs attached, through Gmail's SMTP (app password)."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = address, to, subject
    msg.set_content(text)
    for path in files:
        with open(path, "rb") as f:
            msg.add_attachment(f.read(), maintype="application", subtype="pdf", filename=os.path.basename(path))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(address, app_password)
        s.send_message(msg)


def deliver(text, subject, files, env=os.environ):
    """Send to every configured channel; one failing channel never stops the other."""
    sent = []
    if env.get("TELEGRAM_BOT_TOKEN") and env.get("TELEGRAM_CHAT_ID"):
        try:
            send_telegram(env["TELEGRAM_BOT_TOKEN"].strip(), env["TELEGRAM_CHAT_ID"].strip(), text, files)
            sent.append("telegram")
        except Exception as e:
            # the message of some errors contains the URL, i.e. the token: log only the type / HTTP code
            log.error(f"Telegram send failed: {type(e).__name__} {getattr(e, 'code', '')}")
    if env.get("GMAIL_ADDRESS") and env.get("GMAIL_APP_PASSWORD"):
        try:
            send_gmail(env["GMAIL_ADDRESS"].strip(), env["GMAIL_APP_PASSWORD"].replace(" ", ""),
                       (env.get("REPORT_EMAIL_TO") or env["GMAIL_ADDRESS"]).strip(), subject, text, files)
            sent.append("email")
        except Exception as e:
            log.error(f"Gmail send failed: {type(e).__name__}")
    if not sent:
        log.warning("no report sent: no channel configured or every channel failed")
    return sent


def main():
    setup_logging()
    t0 = time.time()
    job = Weekly()
    try:
        with open(os.path.join(CACHE_DIR, "ticker_db.json"), encoding="utf-8") as f:
            job.ticker_db = json.load(f)        # the nightly job keeps it fresh
    except Exception:
        job._build_ticker_db()
    cap = int(os.environ.get("WEEKLY_MAX_TICKERS") or 0)
    if cap > 0:
        full = job._top20_market_tickers
        job._top20_market_tickers = lambda m: full(m)[:cap]
    rows, label = job._mb_scan("all")
    now = datetime.now(IST)
    when, day = now.strftime("%d %b %Y %H:%M IST"), now.strftime("%Y-%m-%d")
    out = os.path.join(ROOT, "weekly_reports")
    os.makedirs(out, exist_ok=True)
    files = [os.path.join(out, f"multibagger_{day}.pdf")]
    generate_multibagger_pdf(files[0], rows, label, when)
    snap = load_last_scan(max_age=8 * 86400)
    if snap:
        files.append(os.path.join(out, f"top20_{day}.pdf"))
        top20_pdf_from_snapshot(files[-1], snap)
    passed = [r["ticker"] for r in rows if r["passed"]]
    text = (f"Weekly stock report - {when}\n\nMultibagger screen: {label}\n"
            + (f"Pass every check: {', '.join(passed[:15])}{' ...' if len(passed) > 15 else ''}\n" if passed else "")
            + ("Top 20: latest nightly scan attached.\n" if snap else "Top 20: no recent scan to attach.\n")
            + "\nA model screen, not investment advice.")
    sent = deliver(text, f"Weekly stock report {day}", files)
    log.info(f"weekly done: {json.dumps({'rows': len(rows), 'sent': sent, 'minutes': round((time.time() - t0) / 60, 1)})}")
    return 0 if sent else 1        # red cross on GitHub when nothing reached you


if __name__ == "__main__":
    sys.exit(main())
