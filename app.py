"""Vercel entrypoint: the web version of the app (see stock_analyzer/web/api.py)."""
from stock_analyzer.web.api import app

__all__ = ["app"]
