#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
demangle_paste.py
=================
Restore a Python source file that was destroyed by a chat/markdown paste
(exactly the damage pattern in "Stock Analyzer Pro v3.5.1"):

  1. HTML entities          &gt; &lt; &amp; &quot; ...   ->  >  <  &  "
  2. Markdown links         [obj.attr](http://obj.attr)  ->  obj.attr
                            (also glued forms:
                               [self.auto](http://self.auto)_refresh_job
                               "[RELIANCE.BO](http://RELIANCE.BO)")
  3. Bold dunders           **init**                     ->  __init__
                            **name**                     ->  __name__
                            **future**                   ->  __future__
  4. Italic underscores     *is*rate_limit               ->  _is_rate_limit
                            *all*india_symbols           ->  _all_india_symbols
                            ... (any *word* pair glued to neighbours)
  5. Targeted one-offs where markdown ate the '*' operator, a tuple
     unpack, or a multi-token italic pair (these CANNOT be fixed with a
     context-free rule):
       - GBM drift line            mu - 0.5  *sigma* * 2
       - BollingerBands line       std  *std_dev  /  std*  std_dev
       - Annualised-vol line       sigma  *np.sqrt(252)*  100
       - Top-20 70/30 combine      (f_pct  *0.70) + (t_pct*  0.30)
       - pie unpack                wedges, *, autotexts = ax*donut.pie
       - rating unpacks            rating,  *=  /  *, rcol =
       - _tbl() calls              *tbl(  ->  _tbl(
       - "change*pct" key
       - *FERNET =* fernet()
       - def *local/_openai/_gemini(ticker, news, price*change_pct...)
       - def *status(now, open*t, close_t)
       - 4 markdown-mangled f-string URLs (reddit/google/bing news)
  6. Optional squeeze of the "double-spaced paste" (blank line between
     every code line). Auto-detected; lines inside triple-quoted strings
     are never touched. Disable with --keep-blank.

Usage
-----
  python demangle_paste.py  stock_analyzer_pro_v3_5_1.py
      -> writes  stock_analyzer_pro_v3_5_1.fixed.py , prints a report,
         and validates the result with ast.parse().

  python demangle_paste.py input.py output.py --inplace --keep-blank
      --inplace   overwrite the input file (keeps <input>.bak backup)
      --keep-blank  leave blank lines alone (no squeeze)

Exit code 0 on success, 1 if the result still fails to parse.
"""

import argparse
import ast
import html
import os
import re
import shutil
import sys


# ---------------------------------------------------------------------------
# Targeted regex repairs (context-free rules can't fix these).
# Applied AFTER html.unescape and BEFORE the generic link/italic passes.
# ---------------------------------------------------------------------------
TARGETED_REGEXES = [
    # GBM drift line:  drift = mu - 0.5  *sigma* * 2  # GBM correct
    (re.compile(r"drift = mu - 0\.5 +\*sigma\* \* 2(\s*# GBM correct)?"),
     r"drift = mu - 0.5 * sigma ** 2\1",
     "GBM drift exponent (sigma ** 2)"),

    # Bollinger line:  return sma + std  *std_dev, sma, sma - std*  std_dev
    (re.compile(r"return sma \+ std +\*std_dev, sma, sma - std\* +std_dev"),
     "return sma + std * std_dev, sma, sma - std * std_dev",
     "BollingerBands std multiplication"),

    # Annualised vol:  vol_ann = sigma  *np.sqrt(252)*  100
    (re.compile(r"vol_ann = sigma +\*np\.sqrt\(252\)\* +100"),
     "vol_ann = sigma * np.sqrt(252) * 100",
     "annualised volatility multiplication"),

    # Top-20 combine:  combined_score = (f_pct  *0.70) + (t_pct*  0.30)
    (re.compile(r"combined_score = \(f_pct +\*0\.70\) \+ \(t_pct\* +0\.30\)"),
     "combined_score = (f_pct * 0.70) + (t_pct * 0.30)",
     "Top-20 combined score multiplication"),

    # pie unpack:  wedges, *,  autotexts = ax*donut.pie
    (re.compile(r"wedges, +\*, +autotexts = ax\*donut\.pie"),
     "wedges, texts, autotexts = ax_donut.pie",
     "pie chart tuple unpack"),

    # rating unpack A:  rating,  *= self.*rating_for(combined)
    (re.compile(r"rating, +\* ?= ?self\.\*rating_for\(combined\)"),
     "rating, _ = self._rating_for(combined)",
     "rating tuple unpack"),

    # rating unpack B:  *, rcol = self.*rating_for(combined)
    (re.compile(r"(?m)^([ \t]*)\*, rcol = self\.\*rating_for\(combined\)"),
     r"\1_, rcol = self._rating_for(combined)",
     "rating tuple unpack (rcol)"),

    # BSE list build:  *bse = [t for t in* in_nse]
    (re.compile(r"\*bse = \[t for t in\* in_nse\]"),
     "_bse = [t for t in _in_nse]",
     "BSE list copied from NSE list"),

    # _bse.extend(_bse_extra)  mangled to  *bse.extend(*bse_extra)
    (re.compile(r"\*bse\.extend\(\*bse_extra\)"),
     "_bse.extend(_bse_extra)",
     "BSE extra list extend"),

    # PDF metrics grid:  box_x = col  *0.48; box_y = y_pos - row*  line_height * 2
    (re.compile(r"box_x = col +\*0\.48; box_y = y_pos - row\* +line_height \* 2"),
     "box_x = col * 0.48; box_y = y_pos - row * line_height * 2",
     "PDF metrics box multiplication"),

    # PDF bbox:  box_y - line_height  *1.5), 0.45, line_height*  1.8,
    (re.compile(r"box_y - line_height +\*1\.5\), 0\.45, line_height\* +1\.8,"),
     "box_y - line_height * 1.5), 0.45, line_height * 1.8,",
     "PDF FancyBboxPatch multiplication"),

    # _tbl("TOP ...", "change*pct", ...) key strings
    (re.compile(r'"change\*pct"'), '"change_pct"', '"change_pct" key'),

    # indented  *tbl(  calls
    (re.compile(r"(?m)^([ \t]*)\*tbl\("), r"\1_tbl(", "_tbl() calls"),

    # def *status(now, open*t, close_t):
    (re.compile(r"def \*status\(now, open\*t, close_t\):"),
     "def _status(now, open_t, close_t):",
     "MarketClock._status def"),

    # *FERNET =* fernet()
    (re.compile(r"\*FERNET =\* fernet\(\)"),
     "_FERNET = _fernet()",
     "_FERNET assignment"),

    # def *local(ticker, news, price*change_pct):
    (re.compile(r"def \*local\(ticker, news, price\*change_pct\):"),
     "def _local(ticker, news, price_change_pct):",
     "AISummarizer._local def"),

    # def *openai(ticker, news, price*change_pct, settings):
    (re.compile(r"def \*openai\(ticker, news, price\*change_pct, settings\):"),
     "def _openai(ticker, news, price_change_pct, settings):",
     "AISummarizer._openai def"),

    # def *gemini(ticker, news, price*change_pct, settings):
    (re.compile(r"def \*gemini\(ticker, news, price\*change_pct, settings\):"),
     "def _gemini(ticker, news, price_change_pct, settings):",
     "AISummarizer._gemini def"),
]

# Bold-eaten dunders.
TARGETED_LITERALS = [
    ("**init**",   "__init__",   "dunder __init__"),
    ("**name**",   "__name__",   "dunder __name__"),
    ("**future**", "__future__", "dunder __future__"),
]

# The 4 markdown-mangled f-string URLs. After html.unescape the entity-encoded
# inner copies become plain '&', so a single literal swap restores each line.
# (Must run BEFORE the generic link stripper because these contain parens.)
TARGETED_URLS = [
    ('f"[https://www.reddit.com/r/{subreddit}/hot.json?limit={min(limit]'
     '(https://www.reddit.com/r/{subreddit}/hot.json?limit={min(limit), 100)}&raw_json=1"',
     'f"https://www.reddit.com/r/{subreddit}/hot.json?limit={min(limit), 100}&raw_json=1"',
     "reddit hot.json URL"),
    ('f"[https://oauth.reddit.com/r/{subreddit}/hot?limit={min(limit]'
     '(https://oauth.reddit.com/r/{subreddit}/hot?limit={min(limit), 100)}&raw_json=1"',
     'f"https://oauth.reddit.com/r/{subreddit}/hot?limit={min(limit), 100}&raw_json=1"',
     "reddit oauth URL"),
    ('f"[https://news.google.com/rss/search?q={q_enc}&hl=en-US&gl=US&ceid=US:en]'
     '(https://news.google.com/rss/search?q={q_enc}&hl=en-US&gl=US&ceid=US:en)"',
     'f"https://news.google.com/rss/search?q={q_enc}&hl=en-US&gl=US&ceid=US:en"',
     "google news RSS URL"),
    ('f"[https://www.bing.com/news/search?q={q_enc}&format=rss]'
     '(https://www.bing.com/news/search?q={q_enc}&format=rss)"',
     'f"https://www.bing.com/news/search?q={q_enc}&format=rss"',
     "bing news RSS URL"),
]

# Generic passes -------------------------------------------------------------
LINK_RE   = re.compile(r"\[([^\[\]]*)\]\(https?://[^\s()]*\)")   # [text](http://...) -> text
ITALIC_RE = re.compile(r"\*([A-Za-z0-9_]+)\*")                    # *word* -> _word_
ENTITY_RE = re.compile(r"&(?:gt|lt|amp|quot|apos|#\d+);")


def demangle(text):
    """Return (fixed_text, report) where report is a list of (rule_label, count)."""
    report = []

    # 1) HTML entities
    n_entities = len(ENTITY_RE.findall(text))
    text = html.unescape(text)
    report.append(("HTML entities (&gt; &lt; &amp; ...)", n_entities))

    # 2) Targeted f-string URL lines (must precede generic link strip)
    for pat, repl, label in TARGETED_URLS:
        c = text.count(pat)
        text = text.replace(pat, repl)
        report.append((f"targeted URL: {label}", c))

    # 3) Targeted regex repairs
    for rx, repl, label in TARGETED_REGEXES:
        text, n = rx.subn(repl, text)
        report.append((f"targeted: {label}", n))

    # 4) Targeted literal dunders
    for pat, repl, label in TARGETED_LITERALS:
        c = text.count(pat)
        text = text.replace(pat, repl)
        report.append((f"targeted: {label}", c))

    # 5) Generic markdown-link strip:  [text](http://...) -> text
    text, n = LINK_RE.subn(r"\1", text)
    report.append(("generic: [text](http://...) link unwrap", n))

    # 6) Generic italics:  *word* -> _word_
    text, n = ITALIC_RE.subn(r"_\1_", text)
    report.append(("generic: *italic* underscore restore", n))

    return text, report


def squeeze_blank_lines(text):
    """If the file looks double-spaced (>30% blank lines), drop blank lines
    that are NOT inside a triple-quoted string. Returns (text, squeezed, n_blank)."""
    lines = text.split("\n")
    n_lines = len(lines)
    n_blank = sum(1 for ln in lines if not ln.strip())
    if n_blank / max(n_lines, 1) < 0.30:
        return text, False, n_blank

    out = []
    in_triple = False
    for ln in lines:
        tcount = ln.count('"""') + ln.count("'''")
        if in_triple or ln.strip():
            out.append(ln)
        if tcount % 2 == 1:            # toggled in/out of a triple-quoted string
            in_triple = not in_triple
    return "\n".join(out), True, n_blank


BOLD_RE = re.compile(r"\*\*[A-Za-z0-9_]+\*\*")   # **word** = markdown bold, not '**' exponent

def residual_scan(text):
    """Look for anything that still smells like paste damage."""
    leftovers = []
    for i, ln in enumerate(text.split("\n"), 1):
        if "](" in ln and "http" in ln:
            leftovers.append((i, "markdown link remnant", ln.strip()[:110]))
        elif ENTITY_RE.search(ln):
            leftovers.append((i, "HTML entity remnant", ln.strip()[:110]))
        elif BOLD_RE.search(ln):
            leftovers.append((i, "markdown **bold** remnant", ln.strip()[:110]))
    return leftovers


def verify_parses(text):
    try:
        ast.parse(text)
        return True, None
    except SyntaxError as e:
        return False, e


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Restore a markdown/entity-mangled Python file.")
    ap.add_argument("input", help="mangled .py file")
    ap.add_argument("output", nargs="?", default=None,
                    help="output file (default: <input>.fixed.py)")
    ap.add_argument("--inplace", action="store_true",
                    help="overwrite the input file (keeps <input>.bak backup)")
    ap.add_argument("--keep-blank", action="store_true",
                    help="don't squeeze double-spaced blank lines")
    args = ap.parse_args(argv)

    with open(args.input, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()

    fixed, report = demangle(raw)

    if not args.keep_blank:
        fixed, squeezed, n_blank = squeeze_blank_lines(fixed)
    else:
        squeezed, n_blank = False, sum(1 for ln in fixed.split("\n") if not ln.strip())

    # ---- output path ----
    if args.inplace:
        out_path = args.input
        shutil.copy2(args.input, args.input + ".bak")
    else:
        out_path = args.output or (args.input + ".fixed.py" if not args.input.endswith(".py")
                                   else re.sub(r"\.py$", ".fixed.py", args.input))

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(fixed)

    # ---- report ----
    print("=" * 64)
    print("DEMANGLE REPORT")
    print("=" * 64)
    total = 0
    for label, count in report:
        if count:
            print(f"  {label:45s} {count:5d}")
            total += count
    print("-" * 64)
    print(f"  {'TOTAL repairs':45s} {total:5d}")
    print(f"  blank lines removed (double-space squeeze): {n_blank if squeezed else 0}")
    print(f"  written to: {out_path}")

    leftovers = residual_scan(fixed)
    print("-" * 64)
    if leftovers:
        print(f"  {len(leftovers)} lines still look suspicious (manual review):")
        for ln_no, kind, snippet in leftovers[:40]:
            print(f"    L{ln_no}: [{kind}] {snippet}")
    else:
        print("  residual scan: clean (no link/entity/** remnants)")

    ok, err = verify_parses(fixed)
    print("-" * 64)
    if ok:
        print("  VALIDATION: ast.parse() OK - file is syntactically valid Python.")
    else:
        print(f"  VALIDATION FAILED: SyntaxError at line {err.lineno}: {err.msg}")
        print(f"    {err.text.strip() if err.text else ''}")
        print("  -> open the output file at that line and finish the last repair by hand.")
    print("=" * 64)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
