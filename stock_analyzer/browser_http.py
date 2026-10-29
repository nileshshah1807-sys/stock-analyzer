"""Browser-grade HTTP for sites whose bot walls reject Python's own TLS handshake.

www.nseindia.com and api.bseindia.com sit behind a CDN that fingerprints the
TLS handshake: urllib gets '403 Access Denied' whatever headers it sends, a
real browser gets the data. curl_cffi (already installed - yfinance depends
on it) replays Chrome's handshake, so those hosts answer again.

BrowserOpener mimics the small part of urllib's opener the app uses
(.open(request, timeout) -> a context manager with .read()), so callers keep
their existing code and error handling. Without curl_cffi everything falls
back to plain urllib."""
from __future__ import annotations
import io
import urllib.error
import urllib.parse
import urllib.request

from stock_analyzer.logsetup import log

try:
    from curl_cffi import requests as _cr
except Exception:   # curl_cffi missing/broken: urllib only
    _cr = None

# hosts that answer 403 to urllib's TLS fingerprint (checked live 2026-10-01)
BROWSER_HOSTS = ("nseindia.com", "bseindia.com")
_IMPERSONATE = "chrome"


def available():
    return _cr is not None


def needs_browser(url):
    """True for hosts that only answer a browser-grade TLS handshake."""
    try:
        host = (urllib.parse.urlsplit(str(url)).hostname or "").lower()
    except Exception:
        return False
    return any(host == h or host.endswith("." + h) for h in BROWSER_HOSTS)


class BrowserResponse:
    """The slice of urllib's response object the app relies on."""
    def __init__(self, status, body, headers=None, url=""):
        self.status = self.code = int(status)
        self.headers = headers or {}
        self.url = url
        self._buf = io.BytesIO(body or b"")

    def read(self, n=-1):
        return self._buf.read() if n is None or n < 0 else self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class BrowserOpener:
    """One cookie-keeping browser session. open() takes a URL string or a
    urllib.request.Request (GET, or POST when it carries data) and raises
    urllib.error.HTTPError on HTTP >= 400, exactly like urllib's openers."""
    def __init__(self):
        if _cr is None:
            raise RuntimeError("curl_cffi is not available")
        self._session = _cr.Session(impersonate=_IMPERSONATE)

    def open(self, req, timeout=15):
        if isinstance(req, urllib.request.Request):
            url, data = req.full_url, req.data
            # the impersonated browser sets its own User-Agent; a foreign one
            # would contradict the TLS fingerprint
            headers = {k: v for k, v in req.header_items() if k.lower() != "user-agent"}
        else:
            url, data, headers = str(req), None, {}
        try:
            if data is not None:
                r = self._session.post(url, data=data, headers=headers, timeout=timeout)
            else:
                r = self._session.get(url, headers=headers, timeout=timeout)
        except Exception as e:
            raise urllib.error.URLError(f"{type(e).__name__}: {e}") from e
        if r.status_code >= 400:
            raise urllib.error.HTTPError(url, r.status_code, r.reason or "HTTP error",
                                         dict(r.headers), io.BytesIO(r.content or b""))
        return BrowserResponse(r.status_code, r.content, dict(r.headers), url)


def browser_fetch(url, timeout=15, headers=None):
    """One-off browser-grade GET -> bytes, or None on any failure."""
    if _cr is None:
        return None
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with BrowserOpener().open(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        e.close()
        log.debug(f"browser fetch HTTP {e.code} for {url}")
    except Exception as e:
        log.debug(f"browser fetch failed for {url}: {e}")
    return None
