"""Plain helpers shared by the tests (fixtures live in conftest.py)."""
import time

import numpy as np
import pandas as pd


def make_frame(close, idx=None, vol=2e6, rng_pct=0.01, end="2026-09-25", tz=None):
    """OHLCV frame around a close series (daily business-day index)."""
    close = np.asarray(close, float)
    if idx is None:
        idx = pd.bdate_range(end=end, periods=len(close), tz=tz)
    return pd.DataFrame({"Open": close * 0.999, "High": close * (1 + rng_pct), "Low": close * (1 - rng_pct),
                         "Close": close, "Volume": np.full(len(close), vol)}, index=idx)


def trend(n=260, drift=0.001, vol=0.01, seed=1, start=100.0):
    rng = np.random.default_rng(seed)
    return start * np.exp(np.cumsum(rng.normal(drift, vol, n)))


def labels_of(widget):
    """All label/button texts under a widget (recursive)."""
    import customtkinter as ctk
    out = []
    for c in widget.winfo_children():
        if isinstance(c, (ctk.CTkLabel, ctk.CTkButton)):
            out.append(str(c.cget("text")))
        out += labels_of(c)
    return out


def run_mainloop_until(app, start_fn, done_fn, timeout=30):
    """Run the REAL Tk mainloop (worker threads marshal Tk calls through it)
    until done_fn() is true."""
    t0 = time.time()

    def poll():
        if done_fn() or time.time() - t0 > timeout:
            app.quit()
            return
        app.after(50, poll)
    app.after(0, lambda: (start_fn(), app.after(50, poll)))
    app.mainloop()


def pump(app, seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.02)
