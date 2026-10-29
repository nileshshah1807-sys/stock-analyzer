#!/usr/bin/env python3
"""Static regression checks for the three UI fixes:
1) ONE autocomplete popup trigger (the KeyRelease binding only - the leaky
   ticker_var trace that spawned 2-3 suggestion windows is gone)
2) watchlist stock deletion (per-row button + '- Remove' for current ticker)
3) Trending tab + its scanner/fetcher machinery fully removed"""
import ast

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
src = open(SRC).read()
tree = ast.parse(src)

fn_names, cls_names, calls = set(), set(), []
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef):
        fn_names.add(node.name)
    elif isinstance(node, ast.ClassDef):
        cls_names.add(node.name)
    elif isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            calls.append(f"{f.value.id}.{f.attr}")
        elif isinstance(f, ast.Name):
            calls.append(f.id)

print("== 1. autocomplete: exactly one trigger, no trace machinery ==")
assert 'ticker_entry.bind("<KeyRelease>", self._show_autocomplete)' in src, \
    "KeyRelease -> _show_autocomplete binding kept"
for banned in ("_start_autocomplete", "_ac_trace", "trace_add"):
    assert banned not in src, f"{banned} must be gone (trace mechanism deleted)"
# the popup must destroy-before-create so one trigger => <=1 window
i = src.index("def _show_autocomplete")
body = src[i:i + 700]
assert "self._hide_autocomplete()" in body, "show destroys any existing popup first"
assert "self._ac_popup = ctk.CTkToplevel(self)" in src, "single popup widget"
assert src.count("CTkToplevel(self)") <= 3, "no other stray toplevel builders in search path"
i = src.index("def _select_ticker")
sel = src[i:i + 420]
assert "self.ticker_var.set(ticker)" in sel and "trace" not in sel, \
    "_select_ticker: plain set (no trace dance) - var.set() cannot spawn a popup"
print("   KeyRelease-only trigger, destroy-before-create, var.set() safe: OK")

print("== 2. watchlist delete: per-row button + '- Remove' current ==")
for name in ("wl_remove", "wl_remove_current"):
    assert name in fn_names, f"{name} exists"
i = src.index("def wl_remove(self, t):")
body = src[i:i + 320]
assert 'self.wl_data["watchlist"].remove(t)' in body, "removes from list"
assert "WatchlistManager.save" in body, "persists to watchlist.json"
assert "self.refresh_watchlist()" in body, "UI refreshes"
# per-row button wired to wl_remove
assert "command=lambda tt=t: self.wl_remove(tt)" in src, "per-row x button -> wl_remove"
# '- Remove' button for whatever is typed in the entry
assert 'text="- Remove"' in src and "command=self.wl_remove_current" in src
i = src.index("def wl_remove_current")
assert "wl_remove(t)" in src[i:i + 500], "current-ticker removal reuses wl_remove"
print("   wl_remove persists+refreshes, row button + '- Remove' both wired: OK")

print("== 3. Trending tab fully removed ==")
tab_list_line = [l for l in src.splitlines() if '"Home", "Overview"' in l][0]
assert '"Trending"' not in tab_list_line, f"tab list clean: {tab_list_line.strip()}"
for gone in ("TrendingScanner", "fetch_yahoo_trending",
             "fetch_stocktwits_trending", "update_trending_tab",
             "_refresh_trending", "_trending_fetch_thread",
             "_render_trending", "_render_trending_row"):
    assert gone not in fn_names and gone not in cls_names, f"{gone} deleted"
    assert gone not in src, f"no dangling reference to {gone}"
assert "trending_status" not in src and "trending_scroll" not in src, "no stray UI attrs"
print("   tab entry, 5 UI methods, scanner class, 2 fetchers - all gone, zero refs left")

print("\nALL UI-FIX REGRESSION TESTS PASSED")
