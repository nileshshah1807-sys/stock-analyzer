#!/usr/bin/env python3
"""DR. NILESH SHAH - STOCK ANALYZER - launcher.

The application now lives in the stock_analyzer/ package next to this file
(split out of what used to be a single 9,700-line script - the last
single-file version is stock_analyzer_pro_v3_5_1.fixed.py.before-split.bak).
This launcher is kept so existing shortcuts and
    python stock_analyzer_pro_v3_5_1.fixed.py
keep working. Equivalent: python -m stock_analyzer
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from stock_analyzer.main import main  # noqa: E402

if __name__ == "__main__":
    main()
