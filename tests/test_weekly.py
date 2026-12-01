"""Weekly report job: Multibagger PDF, Telegram / Gmail delivery, end-to-end run (all offline)."""
import json
import os
import sys

from pypdf import PdfReader

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import weekly  # noqa: E402
from stock_analyzer.reports import generate_multibagger_pdf  # noqa: E402

ROW = {"ticker": "GOOD.NS", "company": "Good Company Limited", "market": "NSE", "price": "Rs4.50", "passed": True,
       "score": 9, "known": 9, "fcf_yield": 0.03,
       "checks": [["Market value", "1,200 cr", True], ["P/E", "18.0", True], ["ROCE / ROE", "22% (3y 20%)", True],
                  ["Sales growth", "20% (5y)", True], ["Profit growth", "25% (5y)", True],
                  ["Debt / equity", "0.20", True], ["Free cash flow (3y)", "90 cr", True],
                  ["Promoter holding", "62.0%", True], ["Assets vs profit growth", "12% vs 20%", None]]}


def _text(path):
    return " ".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)


def test_multibagger_pdf_lists_rows_pages_and_handles_empty(tmp_path):
    rows = [dict(ROW, ticker=f"T{i}.NS", passed=i % 2 == 0) for i in range(25)]
    out = tmp_path / "mb.pdf"
    generate_multibagger_pdf(str(out), rows, "All markets: 13 pass, 12 miss one check, from 900 candidates",
                             "06 Dec 2026 08:40 IST")
    txt = _text(out)
    assert len(PdfReader(str(out)).pages) == 2, "18 rows per page"
    assert "T0.NS" in txt and "T24.NS" in txt and "PASS" in txt and "1 miss" in txt and "Rs4.50" in txt
    assert "DR. NILESH SHAH" in txt and "not investment advice" in txt
    out2 = tmp_path / "empty.pdf"
    generate_multibagger_pdf(str(out2), [], "All markets: 0 pass", "x")
    assert "No company fits the rules this week" in _text(out2)


class _Resp:
    def read(self):
        return b"{}"


def test_deliver_sends_both_and_one_failure_does_not_stop_the_other(tmp_path, monkeypatch):
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    calls, mails = [], []
    monkeypatch.setattr(weekly.urllib.request, "urlopen", lambda req, timeout=0: calls.append(req) or _Resp())

    class FakeSMTP:
        def __init__(self, host, port, timeout=0):
            assert (host, port) == ("smtp.gmail.com", 465)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def login(self, user, pw):
            assert (user, pw) == ("me@gmail.com", "app-pass")
        def send_message(self, msg):
            mails.append(msg)
    monkeypatch.setattr(weekly.smtplib, "SMTP_SSL", FakeSMTP)
    env = {"TELEGRAM_BOT_TOKEN": " 123:abc ", "TELEGRAM_CHAT_ID": "42 ", "GMAIL_ADDRESS": "me@gmail.com",
           "GMAIL_APP_PASSWORD": "app-pass"}
    assert weekly.deliver("hello", "subj", [str(pdf)], env) == ["telegram", "email"]
    assert [c.full_url for c in calls][0] == "https://api.telegram.org/bot123:abc/sendMessage", "pasted spaces removed"
    assert [c.full_url.rsplit("/", 1)[1] for c in calls] == ["sendMessage", "sendDocument"]
    assert b"%PDF-1.4 test" in calls[1].data and b'name="chat_id"' in calls[1].data
    m = mails[0]
    assert m["To"] == "me@gmail.com" and m["Subject"] == "subj"
    assert [a.get_filename() for a in m.iter_attachments()] == ["r.pdf"]
    # Telegram down: the email still goes
    def boom(req, timeout=0):
        raise OSError("network down")
    monkeypatch.setattr(weekly.urllib.request, "urlopen", boom)
    assert weekly.deliver("hello", "subj", [str(pdf)], env) == ["email"]
    assert weekly.deliver("hello", "subj", [str(pdf)], {}) == [], "no secrets: nothing sent, no crash"


def test_weekly_run_end_to_end(tmp_path, monkeypatch):
    (tmp_path / "ticker_db.json").write_text(json.dumps({"GOOD.NS": {"region": "IN", "name": "Good"}}))
    monkeypatch.setattr(weekly, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(weekly, "ROOT", str(tmp_path))
    monkeypatch.setattr(weekly.Weekly, "_mb_scan", lambda self, m: ([ROW], "All markets: 1 pass, 0 miss one check"))
    snap = {"rows": [{"ticker": "AAA", "company": "A", "market": "US", "price": "$10.00", "fundamental": 70,
                      "fundamental_adj": 60, "technical": 65, "combined": 66, "risk": 70, "momentum": 60,
                      "beta": 1.2, "beta_pct": 46, "coverage": 0.8}], "market": "all", "total_scored": 100}
    monkeypatch.setattr(weekly, "load_last_scan", lambda max_age=0: snap)
    sent = {}
    monkeypatch.setattr(weekly, "deliver", lambda text, subject, files: sent.update(text=text, files=files) or ["telegram"])
    assert weekly.main() == 0
    names = sorted(os.path.basename(f) for f in sent["files"])
    assert names[0].startswith("multibagger_") and names[1].startswith("top20_") and len(names) == 2
    assert all(os.path.getsize(f) > 5000 for f in sent["files"])
    assert "Pass every check: GOOD.NS" in sent["text"] and "not investment advice" in sent["text"]
