"use strict";
// Dr. Nilesh Shah Stock Analyzer - web version. Plain JS, no build step.
// All numbers come from the Python API (/api/*), which reuses the desktop
// app's data sources and scoring; this file only fetches and draws.

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window: per-session only */ } },
};
const TICKER_RE = /^[A-Z0-9.\-^&]{1,20}$/;
const TABS = ["Home", "Overview", "Charts", "Fundamental", "Technical", "Score", "News", "AI Summary", "Chat",
  "Forecast", "Top 20", "Shareholding", "Business Orders"];
const GLOBAL_TABS = new Set(["Home", "Top 20"]);          // everything else needs an analysed stock
const slug = (t) => t.toLowerCase().replace(/[^a-z0-9]+/g, "-");

const state = { ticker: null, period: "1y", stock: null, tab: "Home", loaded: {}, charts: [], chat: {}, home: null };

// ------------------------------------------------------------ helpers
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : msg; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  return r.json();
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
function setStatus(text, err = false) { const s = $("#status"); s.textContent = text || ""; s.classList.toggle("err", !!err); }
const spin = (t) => `<p class="muted"><span class="spinner" aria-hidden="true"></span>${esc(t)}</p>`;
const num = (v, d = 2) => (v === null || v === undefined || Number.isNaN(+v) ? "-" : (+v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
const signed = (v, d = 2, suffix = "%") => (v === null || v === undefined ? "-" : `${v >= 0 ? "+" : ""}${(+v).toFixed(d)}${suffix}`);
const cls = (v, eps = 0) => (v > eps ? "up" : v < -eps ? "down" : "muted");
const isIndia = (t) => /\.(NS|BO)$/.test(t || "");
const cur = (t) => (isIndia(t) ? "Rs" : "$");
function indianGroup(n) {
  const s = String(Math.round(Math.abs(n))); const tail = s.slice(-3); let head = s.slice(0, -3); const parts = [];
  while (head.length > 2) { parts.unshift(head.slice(-2)); head = head.slice(0, -2); }
  if (head) parts.unshift(head);
  return (n < 0 ? "-" : "") + [...parts, tail].join(",");
}
function fmtCap(v, india) {          // same scale as the desktop: Rs crores / $T $B $M
  if (!v) return "N/A";
  if (india) return v >= 1e7 ? `Rs${indianGroup(v / 1e7)} Cr` : `Rs${(v / 1e5).toFixed(1)} lakh`;
  return v >= 1e12 ? `$${(v / 1e12).toFixed(2)}T` : v >= 1e9 ? `$${(v / 1e9).toFixed(2)}B` : `$${(v / 1e6).toFixed(1)}M`;
}
function when(ts) {                   // epoch seconds -> local time + age
  if (!ts) return "unknown time";
  const age = Date.now() / 1000 - ts;
  const ago = age < 90 ? "just now" : age < 3600 ? `${Math.floor(age / 60)} min ago` : age < 86400 ? `${Math.round(age / 3600)} h ago` : `${Math.round(age / 86400)} days ago`;
  return `${new Date(ts * 1000).toLocaleString(undefined, { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })} (${ago})`;
}
function download(name, text, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
}
const csvCell = (v) => { const s = String(v ?? ""); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const panel = (tab) => $(`#panel-${slug(tab)}`);
const head = (title, sub = "") => `<div class="page-head"><h1>${esc(title)}</h1>${sub ? `<span class="sub">${esc(sub)}</span>` : ""}</div>`;

// ------------------------------------------------------------ tabs
function buildTabs() {
  $("#tabs").innerHTML = TABS.map((t) => `<button role="tab" id="tab-${slug(t)}" aria-controls="panel-${slug(t)}" aria-selected="false" type="button">${esc(t)}</button>`).join("");
  $("#panels").innerHTML = TABS.map((t) => `<section class="panel" role="tabpanel" id="panel-${slug(t)}" aria-labelledby="tab-${slug(t)}" hidden></section>`).join("");
  $("#tabs").addEventListener("click", (e) => { const b = e.target.closest("button[role=tab]"); if (b) selectTab(TABS.find((t) => `tab-${slug(t)}` === b.id)); });
}
function selectTab(tab) {
  state.tab = tab;
  for (const t of TABS) {
    $(`#tab-${slug(t)}`).setAttribute("aria-selected", String(t === tab));
    panel(t).hidden = t !== tab;
  }
  if (!GLOBAL_TABS.has(tab) && !state.ticker) {
    panel(tab).innerHTML = head(tab) + `<p class="empty">Search a stock in the sidebar (name, symbol or BSE code) and press Analyze.</p>`;
    return;
  }
  // one click loads the tab - once per stock (Home / Top 20 once per visit)
  if (!state.loaded[tab]) { state.loaded[tab] = true; (LOADERS[tab] || (() => {}))(); }
}

// ------------------------------------------------------------ analyse a stock
async function analyze(raw) {
  const q = String(raw || "").trim().toUpperCase();
  if (!q) return;
  state.period = $("#period").value;
  setStatus(`Loading ${q}...`);
  try {
    const s = await api(`/api/stock/${encodeURIComponent(q)}?period=${state.period}`);
    state.ticker = s.ticker; state.stock = s;
    state.loaded = { Home: state.loaded.Home, "Top 20": state.loaded["Top 20"] };
    $("#q").value = s.ticker;
    history.replaceState(null, "", `?t=${encodeURIComponent(s.ticker)}`);
    setStatus(`${s.ticker} loaded - ${s.chart.t.length} daily bars, ${s.news.length} news`);
    $("#pdfBtn").href = `/api/report/${encodeURIComponent(s.ticker)}.pdf?period=${state.period}`;
    $("#pdfBtn").setAttribute("aria-disabled", "false");
    $("#csvBtn").disabled = false;
    selectTab(GLOBAL_TABS.has(state.tab) ? "Overview" : state.tab);
  } catch (e) {
    setStatus(`Could not load ${q}: ${e.message}`, true);
  }
}
function freshness(s) {
  const m = s.meta || {};
  const src = m.price_src === "yahoo" ? "Yahoo Finance" : m.price_src;
  const asof = typeof m.price_asof === "number" && m.price_asof > 1e9 ? when(m.price_asof).split(" (")[0] : (m.price_asof || "");
  return `LIVE | Price: ${src || "n/a"}${asof ? `, as of ${asof}` : ""} | Fundamentals: ${m.fund_src || "n/a"} | fetched ${when(m.fetched_at)} | last daily bar ${String(m.last_bar || "").slice(0, 10)}`;
}

function renderOverview() {
  const s = state.stock; const p = panel("Overview");
  const colors = ["", s.change_val >= 0 ? "up" : "down", "up", "down", "info", "up", "down", "warn"];
  p.innerHTML = `<div class="card"><h1 class="up" style="font-size:1.8rem">${esc(s.ticker)}</h1>
      <div style="font-size:1.15rem;font-weight:700">${esc(s.name)}</div>
      <div class="muted">${esc(s.sector || "N/A")} | ${esc(s.industry || "N/A")} | ${esc(s.country || "N/A")}</div>
      <div class="fresh">${esc(freshness(s))}</div></div>
    <div class="grid cards">${s.cards.map(([label, val], i) => `<div class="card stat"><div class="card-label">${esc(label)}</div><div class="card-value ${colors[i]}">${esc(val)}</div></div>`).join("")}</div>
    ${s.summary ? `<div class="card"><h3>Business Summary</h3><p>${esc(s.summary)}</p></div>` : ""}`;
}

function renderFundamental() {
  const s = state.stock;
  panel("Fundamental").innerHTML = head(`Fundamental Analysis - ${s.ticker}`) + (s.pe_note ? `<p class="fresh">${esc(s.pe_note)}</p>` : "")
    + `<div class="grid cols">${s.fundamentals.map((c) => `<div class="card"><h3>${esc(c.category)}</h3>${c.rows.map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><span class="num">${esc(v)}</span></div>`).join("")}</div>`).join("")}</div>`;
}

function renderTechnical() {
  const t = state.stock.technical;
  panel("Technical").innerHTML = head(`Technical Analysis - ${state.stock.ticker}`)
    + `<div class="grid cols"><div class="card"><h3>Moving Averages</h3>${t.sma.map(([p, v, above]) => `<div class="kv"><span>SMA ${p}</span><span class="num ${above ? "up" : "down"}">${num(v)} - price ${above ? "above" : "below"}</span></div>`).join("")}</div>
      <div class="card"><h3>Oscillators</h3>${t.osc.map(([n, v, r]) => `<div class="kv"><span>${esc(n)}</span><span class="num">${esc(v)} ${r ? `<span class="muted">${esc(r)}</span>` : ""}</span></div>`).join("")}</div></div>`
    + (t.close_only ? `<p class="warn">Price history for this stock is CLOSING PRICES ONLY (bseindia.com - Yahoo has no coverage), so range-based indicators are not shown and not scored.</p>` : "");
}

function scoreCard(title, pct, details, zones) {
  const color = pct >= 70 ? "up" : pct >= 40 ? "warn" : "down";
  const zone = zones[pct >= 80 ? 0 : pct >= 60 ? 1 : pct >= 40 ? 2 : pct >= 20 ? 3 : 4];
  return `<div class="card score-card"><h3>${esc(title)}</h3><div class="big ${color}">${num(pct, 0)}%</div><div class="zone ${color}">${zone}</div>
    <div class="table-wrap"><table><tbody>${details.slice(0, 12).map(([m, v, sig, pts]) => `<tr><td>${esc(m)}</td><td class="n">${esc(v)}</td><td>${esc(sig)}</td><td class="n muted">${pts} pts</td></tr>`).join("")}</tbody></table></div></div>`;
}
function renderScore() {
  const s = state.stock; const sc = s.scores;
  const ctx = `Scored on ${sc.bars} daily bars${sc.window_end ? ` to ${String(sc.window_end).slice(0, 10)}` : ""} (1y window, same as the Daily Top 20) | benchmark: ${sc.bench_name || "unavailable - relative strength / computed beta skipped"} | sector rules: ${sc.family}${sc.sector_relative ? " (P/E & P/B vs sector median)" : ""}`;
  const beta = sc.beta.details.map(([m, v, sig, pts]) => [m, sc.beta_value !== null ? `${v} (${sc.beta_src})` : v, sig, pts]);
  const oc = sc.overall >= 70 ? "up" : sc.overall >= 40 ? "warn" : "down";
  panel("Score").innerHTML = head(`Overall score - ${s.ticker}`, "STRONG 70+ | POSITIVE 55+ | NEUTRAL 40+ | WEAK below 40 - a model score, not a recommendation")
    + `<p class="fresh">${esc(ctx)}</p>
    <div class="card overall"><h3>OVERALL RATING</h3><div class="big ${oc}">${num(sc.overall, 0)}%</div><div class="zone ${oc}" style="font-size:1.2rem;font-weight:800">${esc(sc.rating)}</div>
      <p class="muted">0.30 x Fundamental (coverage-adj) + 0.20 x Technical + 0.10 x News + 0.10 x Momentum + 0.10 x Risk + 0.10 x Beta + 0.10 x Ownership - same formula as the Daily Top 20</p></div>
    <div class="grid cols">
      ${scoreCard(`Fundamental (${sc.family} rules, x ${num(sc.fund.coverage * 100, 0)}% data coverage)`, sc.fund.pct, sc.fund.details, ["EXCELLENT", "GOOD", "FAIR", "WEAK", "POOR"])}
      ${scoreCard("Technical (trend confirmation)", sc.tech.pct, sc.tech.details, ["STRONG", "HEALTHY", "NEUTRAL", "WEAK", "POOR"])}
      ${scoreCard("Momentum", sc.mom.pct, sc.mom.details, ["STRONG", "RISING", "NEUTRAL", "FADING", "FALLING"])}
      ${scoreCard("Risk (higher = safer)", sc.risk.pct, sc.risk.details, ["VERY SAFE", "SAFE", "MODERATE", "RISKY", "VERY RISKY"])}
      ${scoreCard("Beta (higher beta = higher score)", sc.beta.pct, beta, ["EXPLOSIVE", "AGGRESSIVE", "ACTIVE", "DEFENSIVE", "LOW"])}
      ${sc.news ? scoreCard("News (positive minus negative headlines)", sc.news.pct, sc.news.details, ["POSITIVE", "UPBEAT", "MIXED", "DOWNBEAT", "NEGATIVE"]) : ""}
      ${sc.own ? scoreCard(isIndia(s.ticker) ? "Ownership (promoter stake after pledged shares)" : "Ownership (institutions + mutual funds holding)", sc.own.pct, sc.own.details, ["VERY HIGH", "HIGH", "MODERATE", "LOW", "VERY LOW"]) : ""}
    </div>${!sc.news || !sc.own ? `<p class="hint">Not scored: ${[!sc.news && "News (no recent headlines)", !sc.own && "Ownership (no figure)"].filter(Boolean).join("; ")} - its 10% is shared over the other parts.</p>` : ""}`;
}

function renderNews() {
  const s = state.stock;
  panel("News").innerHTML = head(`Latest News - ${s.ticker}`) + `<div class="row"><button class="btn small" type="button" id="newsRefresh">Refresh</button></div>`
    + (s.news.length ? `<div class="card">${s.news.map((n) => `<div class="news-item">${n.link ? `<a href="${esc(n.link)}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>` : `<strong>${esc(n.title)}</strong>`}
        <div class="muted" style="font-size:.8rem"><span class="tag">${esc(n.source || "News")}</span> ${esc(n.publisher)} ${n.published ? `| ${esc(String(n.published).slice(0, 25))}` : ""}</div></div>`).join("")}</div>`
      : `<p class="empty">No news found.</p>`);
  $("#newsRefresh").onclick = () => analyze(s.ticker);
}

// ------------------------------------------------------------ charts
function clearCharts() { state.charts.forEach((c) => c.remove()); state.charts = []; }
function newChart(el, height) {
  const chart = LightweightCharts.createChart(el, {
    height, layout: { background: { color: css("--card") }, textColor: css("--text-soft") },
    grid: { vertLines: { color: css("--card-alt") }, horzLines: { color: css("--card-alt") } },
    rightPriceScale: { borderColor: css("--border") }, timeScale: { borderColor: css("--border") },
    crosshair: { mode: 0 }, autoSize: true,
  });
  state.charts.push(chart);
  return chart;
}
const line = (t, v) => t.map((d, i) => ({ time: d, value: v[i] })).filter((p) => p.value !== null && p.value !== undefined);
function renderCharts() {
  const s = state.stock; const c = s.chart; const p = panel("Charts");
  const opts = store.get("chartOpts", { type: "candles", sma: true, bb: false });
  p.innerHTML = head(`Charts - ${s.ticker}`, `${c.t.length} daily bars`) + `<div class="card">
      <div class="chart-tools">
        <label><input type="radio" name="ctype" value="candles" ${opts.type === "candles" ? "checked" : ""}> Candles</label>
        <label><input type="radio" name="ctype" value="line" ${opts.type === "line" ? "checked" : ""}> Line</label>
        <label><input type="checkbox" id="optSma" ${opts.sma ? "checked" : ""}> SMA 20/50/200</label>
        <label><input type="checkbox" id="optBb" ${opts.bb ? "checked" : ""}> Bollinger</label>
      </div>
      <div class="chart-box" id="chMain"></div>
      <div class="legend"><span><i style="background:${css("--yellow")}"></i>SMA 20</span><span><i style="background:${css("--blue")}"></i>SMA 50</span><span><i style="background:${css("--red")}"></i>SMA 200</span></div>
    </div>
    <div class="card"><h3>RSI (14)</h3><div class="chart-box small" id="chRsi"></div></div>
    <div class="card"><h3>MACD (12, 26, 9)</h3><div class="chart-box small" id="chMacd"></div></div>
    <div class="card" id="cmpCard" hidden><h3>Relative performance (rebased to 100)</h3><div class="chart-box small" id="chCmp" style="height:260px"></div><div class="legend" id="cmpLegend"></div></div>`;
  clearCharts();
  const green = css("--green"), red = css("--red");
  const main = newChart($("#chMain"), 420);
  if (opts.type === "candles") {
    main.addCandlestickSeries({ upColor: green, downColor: red, borderVisible: false, wickUpColor: green, wickDownColor: red })
      .setData(c.t.map((d, i) => ({ time: d, open: c.o[i], high: c.h[i], low: c.l[i], close: c.c[i] })).filter((b) => b.close !== null));
  } else {
    main.addAreaSeries({ lineColor: css("--blue"), topColor: "rgba(0,229,255,.25)", bottomColor: "rgba(0,229,255,0)" }).setData(line(c.t, c.c));
  }
  const vol = main.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" } });
  main.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
  vol.setData(c.t.map((d, i) => ({ time: d, value: c.v[i] || 0, color: (c.c[i] ?? 0) >= (c.o[i] ?? 0) ? "rgba(57,255,20,.35)" : "rgba(255,45,149,.35)" })));
  if (opts.sma) {
    [["sma20", "--yellow"], ["sma50", "--blue"], ["sma200", "--red"]].forEach(([k, col]) => main.addLineSeries({ color: css(col), lineWidth: 1, priceLineVisible: false, lastValueVisible: false }).setData(line(c.t, c[k])));
  }
  if (opts.bb) {
    ["bb_up", "bb_lo"].forEach((k) => main.addLineSeries({ color: css("--muted"), lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false }).setData(line(c.t, c[k])));
  }
  main.timeScale().fitContent();
  const rsi = newChart($("#chRsi"), 160);
  const rs = rsi.addLineSeries({ color: css("--blue"), lineWidth: 1 }); rs.setData(line(c.t, c.rsi));
  rs.createPriceLine({ price: 70, color: red, lineStyle: 2, lineWidth: 1 }); rs.createPriceLine({ price: 30, color: green, lineStyle: 2, lineWidth: 1 });
  rsi.timeScale().fitContent();
  const macd = newChart($("#chMacd"), 160);
  macd.addHistogramSeries({ priceLineVisible: false }).setData(c.t.map((d, i) => ({ time: d, value: c.macd_hist[i], color: (c.macd_hist[i] ?? 0) >= 0 ? "rgba(57,255,20,.5)" : "rgba(255,45,149,.5)" })).filter((p) => p.value !== null));
  macd.addLineSeries({ color: css("--blue"), lineWidth: 1, priceLineVisible: false }).setData(line(c.t, c.macd));
  macd.addLineSeries({ color: css("--yellow"), lineWidth: 1, priceLineVisible: false }).setData(line(c.t, c.macd_signal));
  macd.timeScale().fitContent();
  // keep the three price charts scrolled together
  const charts = [main, rsi, macd];
  charts.forEach((ch) => ch.timeScale().subscribeVisibleLogicalRangeChange((r) => { if (r) charts.filter((o) => o !== ch).forEach((o) => o.timeScale().setVisibleLogicalRange(r)); }));
  p.querySelectorAll("input[name=ctype], #optSma, #optBb").forEach((el) => el.addEventListener("change", () => {
    store.set("chartOpts", { type: p.querySelector("input[name=ctype]:checked").value, sma: $("#optSma").checked, bb: $("#optBb").checked });
    renderCharts();
  }));
  renderCompare();
}
async function renderCompare() {
  const syms = $("#compare").value.split(",").map((x) => x.trim().toUpperCase()).filter((x) => TICKER_RE.test(x)).slice(0, 5);
  if (!syms.length || !$("#cmpCard")) return;
  $("#cmpCard").hidden = false;
  const s = state.stock;
  const series = [{ ticker: s.ticker, t: s.chart.t, c: s.chart.c }];
  for (const sym of syms) {
    try { series.push(await api(`/api/history/${encodeURIComponent(sym)}?period=${state.period}`)); } catch (e) { setStatus(`Compare: ${sym} - ${e.message}`, true); }
  }
  if (!$("#chCmp")) return;            // user moved on
  const ch = newChart($("#chCmp"), 260);
  const colors = [css("--accent"), css("--blue"), css("--yellow"), css("--red"), css("--muted"), css("--text")];
  series.forEach((sr, i) => {
    const pts = line(sr.t, sr.c); if (!pts.length) return;
    const base = pts[0].value;
    ch.addLineSeries({ color: colors[i % colors.length], lineWidth: i ? 1 : 2, priceLineVisible: false }).setData(pts.map((x) => ({ time: x.time, value: (x.value / base) * 100 })));
  });
  ch.timeScale().fitContent();
  $("#cmpLegend").innerHTML = series.map((sr, i) => `<span><i style="background:${colors[i % colors.length]}"></i>${esc(sr.ticker)}</span>`).join("");
}

// ------------------------------------------------------------ AI summary & chat
function aiSettings() { return store.get("ai", { provider: "local", key: "", model: "" }); }
async function renderAiSummary() {
  const p = panel("AI Summary"); const t = state.ticker; const ai = aiSettings();
  p.innerHTML = head(`AI News Summary - ${t}`, ai.provider === "local" ? "built-in local engine" : `${ai.provider} (your key)`) + spin("Reading the headlines...");
  try {
    const r = await post("/api/ai-summary", { ticker: t, period: state.period, provider: ai.provider, key: ai.key, model: ai.model });
    if (state.ticker !== t) return;
    p.innerHTML = head(`AI News Summary - ${t}`) + `<div class="card pre">${esc(r.text)}</div><button class="btn small" type="button" id="aiAgain">Regenerate</button>`;
    $("#aiAgain").onclick = renderAiSummary;
  } catch (e) { p.innerHTML = head(`AI News Summary - ${t}`) + `<p class="down">${esc(e.message)}</p>`; }
}
function renderChat() {
  const t = state.ticker; const log = (state.chat[t] = state.chat[t] || []);
  panel("Chat").innerHTML = head(`Chat about ${t}`, "answers use this stock's scores, prices and news")
    + `<div class="card"><div class="chat-log" id="chatLog" aria-live="polite">${log.map((m) => `<div class="msg ${m.role}">${esc(m.text)}</div>`).join("") || `<p class="muted">Ask anything about ${esc(t)}.</p>`}</div>
      <div class="quick">${["How strong is it?", "Why is it moving?", "What are the risks?", "Is it overvalued?"].map((q) => `<button class="btn small ghost" type="button" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>
      <form class="chat-form" id="chatForm"><input type="text" id="chatIn" maxlength="500" placeholder="Ask about ${esc(t)}..." aria-label="Your question">
        <button class="btn primary" type="submit">Send</button><button class="btn ghost" type="button" id="chatClear">Clear</button></form></div>`;
  const send = async (q) => {
    q = q.trim(); if (!q) return;
    log.push({ role: "user", text: q }); log.push({ role: "ai", text: "Thinking..." }); renderChat();
    const ai = aiSettings();
    try {
      const r = await post("/api/chat", { ticker: t, period: state.period, question: q, provider: ai.provider, key: ai.key, model: ai.model });
      log[log.length - 1].text = r.answer;
    } catch (e) { log[log.length - 1].text = `Error: ${e.message}`; }
    if (state.ticker === t) renderChat();   // even from another tab, or "Thinking..." stays on screen
  };
  $("#chatForm").onsubmit = (e) => { e.preventDefault(); send($("#chatIn").value); };
  panel("Chat").querySelectorAll("[data-q]").forEach((b) => (b.onclick = () => send(b.dataset.q)));
  $("#chatClear").onclick = () => { state.chat[t] = []; renderChat(); };
  const el = $("#chatLog"); el.scrollTop = el.scrollHeight;
}

// ------------------------------------------------------------ forecast
async function renderForecast() {
  const p = panel("Forecast"); const t = state.ticker;
  const o = store.get("fcOpts", { days: 30, trend: false });
  p.innerHTML = head("Projected Price Range", `Monte Carlo range of likely prices (not a price call) - ${t}`)
    + `<div class="card chart-tools">Sessions: ${[7, 14, 30, 60].map((d) => `<label><input type="radio" name="fcd" value="${d}" ${o.days === d ? "checked" : ""}> ${d}</label>`).join("")}
      <label><input type="checkbox" id="fcTrend" ${o.trend ? "checked" : ""}> Recent trend x0.25</label></div><div id="fcBody">${spin("Simulating 2,000 price paths...")}</div>`;
  p.querySelectorAll("input[name=fcd], #fcTrend").forEach((el) => el.addEventListener("change", () => {
    store.set("fcOpts", { days: +p.querySelector("input[name=fcd]:checked").value, trend: $("#fcTrend").checked }); renderForecast();
  }));
  try {
    const f = await api(`/api/forecast/${encodeURIComponent(t)}?days=${o.days}&trend=${o.trend}`);
    if (state.ticker !== t || !$("#fcBody")) return;
    const end = f.median.length - 1; const move = (f.median[end] / f.last_price - 1) * 100; const c = f.currency;
    $("#fcBody").innerHTML = `<div class="grid cards">
        <div class="card stat"><div class="card-label">Current</div><div class="card-value">${c}${num(f.last_price)}</div></div>
        <div class="card stat"><div class="card-label">Median in ${f.days} sessions</div><div class="card-value ${cls(move)}">${c}${num(f.median[end])} (${signed(move, 1)})</div></div>
        <div class="card stat"><div class="card-label">Likely range (68%)</div><div class="card-value info">${c}${num(f.lower_68[end])} - ${c}${num(f.upper_68[end])}</div></div>
        <div class="card stat"><div class="card-label">Wide range (95%)</div><div class="card-value warn">${c}${num(f.lower_95[end])} - ${c}${num(f.upper_95[end])}</div></div></div>
      <div class="card"><div class="chart-box" id="chFc"></div><div class="legend"><span><i style="background:${css("--text")}"></i>price</span><span><i style="background:${css("--accent")}"></i>median</span><span><i style="background:${css("--blue")}"></i>68% range</span><span><i style="background:${css("--yellow")}"></i>95% range</span></div></div>
      <p class="hint">Volatility ${num(f.volatility, 1)}% a year from the last year's daily moves. ${o.trend ? "Keeps a quarter of the recent trend." : "Assumes no direction."} Dates are real trading sessions. A range of outcomes, not a prediction.</p>`;
    clearCharts();
    const ch = newChart($("#chFc"), 380);
    ch.addLineSeries({ color: css("--text"), lineWidth: 2, priceLineVisible: false }).setData(line(f.history.t, f.history.c));
    const fut = (k, color, w, style = 0) => ch.addLineSeries({ color, lineWidth: w, lineStyle: style, priceLineVisible: false, lastValueVisible: false }).setData(line(f.dates, f[k]));
    fut("median", css("--accent"), 2); fut("lower_68", css("--blue"), 1, 2); fut("upper_68", css("--blue"), 1, 2); fut("lower_95", css("--yellow"), 1, 1); fut("upper_95", css("--yellow"), 1, 1);
    ch.timeScale().fitContent();
  } catch (e) { if ($("#fcBody")) $("#fcBody").innerHTML = `<p class="down">${esc(e.message)}</p>`; }
}

// ------------------------------------------------------------ home
async function renderHome() {
  const p = panel("Home");
  p.innerHTML = head("Market Dashboard", "live movers from the 300 largest US companies and the NIFTY 200") + spin("Scanning the markets (up to a minute on the first visit)...");
  try {
    const h = (state.home = await api("/api/home"));
    const chips = Object.entries(h.indices || {}).map(([n, q]) => `<span class="chip"><b>${esc(n)}</b>${num(q.price)} <span class="${cls(q.change_pct)}">${signed(q.change_pct)}</span></span>`).join("");
    const clock = (name, c) => `<div class="card stat"><div class="card-label">${name}</div><div class="card-value"><span class="badge ${c.is_open ? "open" : ""}">${c.is_open ? "LIVE" : c.holiday ? "HOLIDAY" : "CLOSED"}</span> <span class="num" data-clock="${name}">${esc(c.event)}</span></div></div>`;
    const table = (title, rows, accent) => `<div class="card"><h3 class="${accent}">${title}</h3><div class="table-wrap"><table><thead><tr><th>Stock</th><th class="n">Change</th><th class="n">Price</th></tr></thead><tbody>
      ${rows.map((r) => `<tr class="clickable" data-t="${esc(r.ticker)}"><td><strong class="info">${esc(r.ticker)}</strong></td><td class="n ${cls(r.change_pct)}">${signed(r.change_pct)}</td><td class="n">${cur(r.ticker)}${num(r.price)}</td></tr>`).join("") || `<tr><td colspan="3" class="muted">No data</td></tr>`}</tbody></table></div></div>`;
    const column = (title, m, label) => `<div><h2>${title} <span class="muted" style="font-weight:400">${esc(label || "")}</span></h2>${table("TOP GAINERS", m.gainers, "up")}${table("TOP LOSERS", m.losers, "down")}${table("TOP VOLUME", m.volume, "info")}${table("TOP TURNOVER", m.turnover, "warn")}</div>`;
    p.innerHTML = head("Market Dashboard", `updated ${when(h.ts)}`) + `<div class="chips" style="margin-bottom:12px">${chips}</div>
      <div class="grid cards" style="margin-bottom:12px">${clock("NYSE", h.clocks.NYSE)}${clock("NSE", h.clocks.NSE)}</div>
      <div class="grid cols">${column("United States", h.us, h.us_label)}${column("India", h.in, h.in_label)}</div>`;
    p.querySelectorAll("tr[data-t]").forEach((tr) => (tr.onclick = () => analyze(tr.dataset.t)));
    tickClocks();
  } catch (e) { p.innerHTML = head("Market Dashboard") + `<p class="down">Market scan failed: ${esc(e.message)}</p><button class="btn" type="button" id="homeRetry">Retry</button>`; $("#homeRetry").onclick = renderHome; }
}
function tickClocks() {
  const h = state.home; if (!h) return;
  const fmt = (s) => { s = Math.max(0, Math.floor(s)); const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60); return d ? `${d}d ${hh}h ${m}m` : `${hh}h ${m}m ${s % 60}s`; };
  for (const name of ["NYSE", "NSE"]) {
    const el = document.querySelector(`[data-clock="${name}"]`); const c = h.clocks[name];
    if (el) el.textContent = `${c.event} ${fmt(c.seconds - (Date.now() / 1000 - h.ts))}`;
  }
}

// ------------------------------------------------------------ top 20
async function renderTop20() {
  const p = panel("Top 20");
  p.innerHTML = head("Daily Top 20 Stock Scores") + spin("Loading the latest scan...");
  try {
    const [d, bt] = await Promise.all([api("/api/top20"), api("/api/backtest").catch(() => ({}))]);
    const scan = d.scan || {}; const rows = scan.rows || [];
    if (!rows.length) { p.innerHTML = head("Daily Top 20 Stock Scores") + `<p class="empty">No scan yet. The full-market scan runs every weekday night; results appear here the next morning.</p>`; return; }
    const market = store.get("t20market", "all");
    const view = rows.filter((r) => market === "all" || (market === "us" ? !isIndia(r.ticker) : isIndia(r.ticker)));
    const rating = (c) => (c >= 70 ? "STRONG" : c >= 55 ? "POSITIVE" : c >= 40 ? "NEUTRAL" : "WEAK");
    const cell = (v) => `<td class="n ${v >= 60 ? "up" : v >= 40 ? "warn" : "down"}">${num(v, 0)}%</td>`;
    p.innerHTML = head("Daily Top 20 Stock Scores", `Last scan: ${when(scan.ts)} | ${(scan.total_scored || 0).toLocaleString()} stocks scored`)
      + `<p class="hint">Overall = 30% Fundamental (coverage-adjusted) + 20% Technical + 10% News + 10% Momentum + 10% Risk + 10% Beta + 10% Ownership (India: promoter stake after pledged shares; US: institutions + mutual funds). Only STRONG / POSITIVE rows (Overall >= ${d.positive_min}) are listed. Penny stocks and illiquid counters are excluded.${scan.fund_off ? " Fundamentals were broadly unavailable for this scan - weights were redistributed." : ""}</p>
      <div class="row wrap"><div class="chart-tools" style="margin:0">${[["all", "All markets"], ["us", "US only"], ["in", "India only"]].map(([v, l]) => `<label><input type="radio" name="t20m" value="${v}" ${market === v ? "checked" : ""}> ${l}</label>`).join("")}</div>
        <button class="btn small" type="button" id="t20csv">CSV</button><a class="btn small" href="/api/top20.pdf" target="_blank" rel="noopener">PDF report</a></div>
      <div class="card table-wrap"><table><thead><tr><th>#</th><th>Stock</th><th>Company</th><th>Market</th><th class="n">Price</th><th class="n">Fund.</th><th class="n">Tech.</th><th class="n">Mom.</th><th class="n">Risk</th><th class="n">Beta</th><th class="n">News</th><th class="n">Own.</th><th class="n">Overall</th><th>Rating</th></tr></thead><tbody>
      ${view.map((r, i) => `<tr class="clickable" data-t="${esc(r.ticker)}"><td>${i + 1}</td><td><strong class="info">${esc(r.ticker)}</strong></td><td>${esc(r.company || "")}</td><td>${esc(r.market || "")}</td><td class="n">${esc(r.price || "")}</td>
        ${cell(r.fundamental_adj ?? r.fundamental)}${cell(r.technical)}${cell(r.momentum ?? 0)}${cell(r.risk ?? 0)}<td class="n">${r.beta === null || r.beta === undefined ? "-" : num(r.beta)}</td>${[r.news, r.ownership].map((v) => (v === null || v === undefined ? `<td class="n muted">-</td>` : cell(v))).join("")}${cell(r.combined)}<td><span class="badge">${rating(r.combined)}</span></td></tr>`).join("")}</tbody></table></div>`
      + renderBacktest(bt);
    p.querySelectorAll("input[name=t20m]").forEach((el) => el.addEventListener("change", () => { store.set("t20market", el.value); renderTop20(); }));
    p.querySelectorAll("tr[data-t]").forEach((tr) => (tr.onclick = () => analyze(tr.dataset.t)));
    $("#t20csv").onclick = () => {
      const cols = ["ticker", "company", "market", "price", "fundamental", "fundamental_adj", "technical", "momentum", "risk", "beta", "news", "ownership", "combined"];
      download("top20.csv", [cols.join(","), ...view.map((r) => cols.map((c) => csvCell(r[c])).join(","))].join("\n"), "text/csv");
    };
  } catch (e) { p.innerHTML = head("Daily Top 20 Stock Scores") + `<p class="down">${esc(e.message)}</p>`; }
}
function renderBacktest(bt) {
  if (!bt || !bt.replay) return "";
  const pct = (v) => (v === null || v === undefined ? "-" : signed(v * 100));
  const tr = bt.track || {}; const sm = tr.summary;
  const names = { us: "US only", in: "India only" };
  return `<h2 style="margin-top:18px">Score back-test <span class="muted" style="font-weight:400">computed ${when(bt.ts)}</span></h2>
    <div class="card"><h3>1. Replay of the price-based half of the score</h3>${bt.replay.error ? `<p class="warn">${esc(bt.replay.error)}</p>` : Object.values(bt.verdicts || {}).map((v) => `<p>${esc(v)}</p>`).join("")}</div>
    <div class="card"><h3>2. Track record of saved Top 20 scans</h3>
      ${sm ? `<p class="${cls(sm.avg_return)}"><strong>${sm.picks} picks from ${sm.scans} scans: average return ${pct(sm.avg_return)} since the scan, ${pct(sm.avg_excess)} versus the index, ${num(sm.pct_up * 100, 0)}% of picks up.</strong></p>` : ""}
      ${(tr.scans || []).length ? `<div class="table-wrap"><table><thead><tr><th>Scan</th><th>Market</th><th class="n">Age</th><th class="n">Picks</th><th class="n">Avg return</th><th class="n">vs index</th><th class="n">Picks up</th></tr></thead><tbody>
        ${tr.scans.slice(0, 15).map((s) => `<tr><td>${when(s.ts).split(" (")[0]}</td><td>${names[s.market] || "All markets"}</td><td class="n">${num(s.days, 0)} d</td><td class="n">${s.picks}</td><td class="n ${cls(s.avg_return)}">${pct(s.avg_return)}</td><td class="n ${cls(s.avg_excess ?? 0)}">${pct(s.avg_excess)}</td><td class="n">${num(s.pct_up * 100, 0)}%</td></tr>`).join("")}</tbody></table></div>
        <p class="hint">Price return since the scan, not adjusted for dividends or splits.</p>` : `<p class="muted">Scans are compared with today's prices once they are a week old.</p>`}</div>`;
}

// ------------------------------------------------------------ shareholding
async function renderShareholding() {
  const p = panel("Shareholding"); const t = state.ticker;
  p.innerHTML = head(`Shareholding Pattern - ${t}`) + spin("Fetching shareholding...");
  try {
    const r = await api(`/api/shareholding/${encodeURIComponent(t)}`);
    if (state.ticker !== t) return;
    if (!r.data || !Object.keys(r.data).length) { p.innerHTML = head(`Shareholding Pattern - ${t}`) + `<p class="empty">No shareholding data found (source unreachable or symbol unknown).</p>`; return; }
    if (r.kind === "IN") return renderShareholdingIndia(p, t, r.data);
    renderShareholdingUS(p, t, r.data, null);
    const h = await api(`/api/shareholding/${encodeURIComponent(t)}/history`).catch(() => ({ h13f: {}, hfund: {}, one_year: null, failed: true }));
    // also when the visitor is on another tab: the panel is kept, and a dropped result left "loading..." forever
    if (state.ticker === t) renderShareholdingUS(p, t, r.data, h);
  } catch (e) { p.innerHTML = head(`Shareholding Pattern - ${t}`) + `<p class="down">${esc(e.message)}</p>`; }
}
function renderShareholdingIndia(p, t, sh) {
  const q = (sh.quarters || []).slice(-4); const n = q.length; const rows = sh.rows || {};
  const labels = [["Promoters / Owners", "promoters"], ["FII (Foreign Inst.)", "fii"], ["DII (Domestic Inst.)", "dii"], ["Government", "government"], ["Public", "public"]];
  const body = labels.filter(([, k]) => rows[k]).map(([name, k]) => {
    const v = rows[k].slice(-4);
    return `<tr><td><strong>${name}</strong></td>${q.map((_, j) => { const d = j && v[j] !== null && v[j - 1] !== null ? v[j] - v[j - 1] : null;
      return `<td class="n">${v[j] === null || v[j] === undefined ? "-" : `${num(v[j])}%`}</td><td class="n ${d === null ? "muted" : cls(d, 0.0001)}">${d === null ? "-" : signed(d, 2, "")}</td>`; }).join("")}</tr>`;
  }).join("");
  const sig = [["promoters", "Promoters"], ["fii", "FII"], ["dii", "DII"]].map(([k, nm]) => {
    const v = rows[k]; if (!v || v.length < 2 || v.slice(-2).includes(null)) return null;
    const base = v.length >= 4 && v[v.length - 4] !== null ? v[v.length - 4] : v[0]; if (base === null) return null;
    const c4 = v[v.length - 1] - base;
    return c4 > 0.2 ? `${nm} INCREASING (+${c4.toFixed(2)}% / 4Q)` : c4 < -0.2 ? `${nm} DECREASING (${c4.toFixed(2)}% / 4Q)` : null;
  }).filter(Boolean);
  p.innerHTML = head(`Shareholding Pattern - ${sh.symbol || t}`, `source: screener.in | last ${n} quarters`)
    + `<div class="card table-wrap"><h3>Quarterly holding pattern (% of shares)</h3><table><thead><tr><th>Holder</th>${q.map((x) => `<th class="n">${esc(x)}</th><th class="n muted">QoQ</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>`
    + (sig.length ? `<p class="${sig.some((s) => s.includes("INCREASING")) ? "up" : "warn"}"><strong>Signal: ${sig.map(esc).join(" | ")}</strong></p>` : "");
}
function renderShareholdingUS(p, t, ow, hist) {
  const loading = !hist; const y = (hist && hist.one_year) || { inst: {}, funds: {}, inst_total: [null, null], funds_total: [null, null] };
  const chg = (now, then, span = "", newIfMissing = false) => {
    if (loading) return `<span class="muted">loading...</span>`;
    if (!now) return `<span class="muted">n/a</span>`;
    if (!then) return newIfMissing ? `<span class="up">new</span>` : `<span class="muted">n/a</span>`;
    const d = (now / then - 1) * 100; return `<span class="${cls(d, 0.05)}">${signed(d, 1)}${esc(span)}</span>`;
  };
  const insiders = ow.insiders_1y ? `<span class="${cls(parseFloat(ow.insiders_1y))}">${esc(ow.insiders_1y)}</span>` : `<span class="muted">n/a</span>`;
  const fundSum = (ow.funds || []).slice(0, 10).reduce((a, h) => a + (parseFloat(h.pct) || 0), 0);
  const summary = [["Insiders / Promoter-class held", ow.insiders_pct, insiders, "open-market buys minus sells (Yahoo insider transactions)"],
    ["Institutions held", ow.institutions_pct, chg(...y.inst_total), "top institutions combined, shares (SEC 13F)"],
    ["Institutions (float)", ow.float_inst_pct, null], ["Institutions count", ow.institutions_count, null],
    ["Top 10 mutual funds / ETFs held", fundSum ? `${fundSum.toFixed(2)}%` : null, chg(...y.funds_total), "top funds combined, shares (SEC N-PORT)"]]
    .filter((r) => r[1]).map(([l, v, one, basis]) => `<tr><td>${l}</td><td class="n"><strong>${esc(v)}</strong></td><td class="n">${one ? `1Y: ${one}` : ""}</td><td class="muted">${basis ? esc(basis) : ""}</td></tr>`).join("");
  const holders = (title, rows, one) => (rows || []).length ? `<div class="card table-wrap"><h3>${title}</h3><table><thead><tr><th>Holder</th><th class="n">Held</th><th class="n">QoQ chg</th><th class="n">1Y chg</th><th>Reported</th></tr></thead><tbody>
    ${rows.slice(0, 10).map((h) => `<tr><td>${esc(h.name)}</td><td class="n">${esc(h.pct || "-")}</td><td class="n ${h.change ? cls(parseFloat(h.change)) : "muted"}">${esc(h.change || "-")}</td><td class="n">${one(h.name)}</td><td>${esc(h.date || "-")}</td></tr>`).join("")}</tbody></table></div>` : "";
  p.innerHTML = head(`Shareholding Pattern - ${t}`, "source: Yahoo Finance (13F institutional ownership) + SEC filings for the 1-year history")
    + `<div class="card table-wrap"><h3>Ownership summary</h3><table><tbody>${summary}</tbody></table></div>`
    + holders("Top institutional holders (FII-equivalent)", ow.institutions, (n) => chg(...(y.inst[n] || [null, null])))
    + holders("Top mutual fund holders", ow.funds, (n) => chg(...(y.funds[n] || [null, null, ""]), true))
    + (loading ? spin("Loading 1-year history from SEC: 13F (institutions) + N-PORT (mutual funds / ETFs), about 20-50 s on the first visit...") : renderThirteenF(t, hist.h13f))
    + `<p class="hint">QoQ chg = Yahoo's change vs that holder's previous filing. 1Y chg = shares held now vs a year earlier (institutions: SEC 13F, same quarter last year; funds: SEC N-PORT, (6M) etc. = shorter filing history). (group) = a Vanguard company that files on its own only since 2026: the change of the whole Vanguard group. n/a = holder not matched to an SEC filer.</p>`;
}
function renderThirteenF(t, res) {
  if (!res || !(res.holders || []).length) return `<p class="muted">No 13F history matched (managers not in the verified list, or the source was unreachable).</p>`;
  const periods = (res.periods || []).slice(0, 4); const stale = new Set(res.stale || []);
  const sh = (v) => (v >= 1e9 ? `${(v / 1e9).toFixed(2)}B` : v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : Math.round(v).toLocaleString());
  const rows = res.holders.map((h) => {
    const q = h.quarters || {}; const own = Object.keys(q).sort().reverse();
    return `<tr><td>${esc(h.name)}${stale.has(h.name) ? " *" : ""}</td>${periods.map((p) => {
      const cell = q[p]; if (!cell || !cell.shares) return `<td class="n">-</td><td class="n muted">-</td>`;
      const k = own.indexOf(p); const older = k >= 0 && k < own.length - 1 ? (q[own[k + 1]] || {}).shares : null;
      const d = older ? (cell.shares / older - 1) * 100 : null;
      return `<td class="n">${sh(cell.shares)}</td><td class="n ${d === null ? "muted" : cls(d, 0.2)}">${d === null ? "-" : signed(d, 1)}</td>`;
    }).join("")}</tr>`;
  }).join("");
  return `<div class="card table-wrap"><h3>${esc(t)} - 13F quarterly position history (shares held)</h3><p class="muted">CUSIP ${esc(res.cusip || "-")} | ${res.holders.length} holders matched</p>
    <table><thead><tr><th>Holder (13F filer)</th>${periods.map((p) => `<th class="n">${esc(p)}</th><th class="n muted">QoQ</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
    ${stale.size ? `<p class="hint">* = this manager's data lags the latest quarter.</p>` : ""}<p class="hint">Source: SEC EDGAR 13F information tables via 13f.info</p></div>`;
}

// ------------------------------------------------------------ business orders
async function renderOrders() {
  const p = panel("Business Orders"); const t = state.ticker;
  p.innerHTML = head(`Business Order Book vs Market Cap - ${t}`) + spin("Fetching orders / backlog...");
  try {
    const bo = await api(`/api/orders/${encodeURIComponent(t)}`);
    if (state.ticker !== t) return;
    if (!bo || !bo.kind) { p.innerHTML = head(`Business Orders - ${t}`) + `<p class="empty">No business-order data found.</p>`; return; }
    const india = bo.kind === "IN"; const mc = bo.market_cap;
    let html = head(`Business Order Book vs Market Cap - ${t}`, bo.source || "")
      + `<div class="grid cards"><div class="card stat"><div class="card-label">MARKET CAP</div><div class="card-value warn">${fmtCap(mc, india)}</div><div class="muted">${esc(bo.company || t)}</div></div>`;
    if (india) {
      const fig = bo.order_book_fig;
      html += fig ? `<div class="card stat"><div class="card-label">ORDER BOOK${fig.as_of ? ` (as on ${esc(fig.as_of)})` : ""}</div><div class="card-value up">Rs${indianGroup(fig.order_book_cr)} Cr</div>
          ${mc ? `<div class="up">ORDER BOOK vs MARKET CAP: ${num((fig.order_book_cr * 1e7) / mc * 100, 1)}%</div>` : ""}<div class="muted">${esc(fig.source || "company filing")}${fig.source_url ? ` - <a href="${esc(fig.source_url)}" target="_blank" rel="noopener noreferrer">source</a>` : ""}</div></div>` : "";
      html += `<div class="card stat"><div class="card-label">ORDER WINS ANNOUNCED (${bo.days} days)</div><div class="card-value">${(bo.announcements || []).length}</div><div class="muted">${bo.count_with_amount || 0} with a stated value, total Rs${indianGroup(bo.stated_sum_cr || 0)} Cr</div></div></div>`;
      if (fig && fig.phrase) html += `<p class="hint">Exact disclosure: "${esc(fig.phrase)}"</p>`;
      html += (bo.announcements || []).length ? `<div class="card table-wrap"><h3>Order / contract-win filings</h3><table><thead><tr><th>Date</th><th>Headline</th><th class="n">Value</th><th></th></tr></thead><tbody>
        ${bo.announcements.map((r) => `<tr><td>${esc(String(r.date || "-").slice(0, 16))}</td><td>${esc(r.headline || "")}</td><td class="n ${r.amount_cr ? "up" : "muted"}">${esc(r.amount_txt || "-")}${r.amount_src ? `<div class="muted" style="font-size:.75rem">${esc(r.amount_src)}</div>` : ""}</td><td>${r.pdf ? `<a href="${esc(r.pdf)}" target="_blank" rel="noopener noreferrer">PDF</a>` : ""}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="empty">No order-win announcements in the last ${bo.days} days.</p>`;
    } else {
      const rows = bo.backlog || [];
      if (rows.length) {
        const l = rows[0];
        html += `<div class="card stat"><div class="card-label">REVENUE BACKLOG (RPO, latest filed)</div><div class="card-value up">$${num(l.val / 1e9, 1)}B</div>
          <div class="up">${mc ? `BACKLOG vs MARKET CAP: ${num(l.val / mc * 100, 1)}%` : ""}</div><div class="muted">as of ${esc(l.end)} (${esc(l.form)}) - ${esc(bo.concept || "")}</div></div>`;
      }
      html += `</div><p class="hint">RPO = remaining performance obligation (ASC 606): contracted revenue not yet delivered - the SEC-filed version of an order book.</p>`;
      if (rows.length) html += `<div class="card table-wrap"><h3>Backlog history (SEC filings)</h3><table><thead><tr><th>Period end</th><th class="n">Backlog</th><th>Form</th><th>Period</th></tr></thead><tbody>
        ${rows.map((r) => `<tr><td>${esc(r.end)}</td><td class="n up">$${num(r.val / 1e9, 1)}B</td><td>${esc(r.form)}</td><td>${esc(r.fp || "")}</td></tr>`).join("")}</tbody></table></div>`;
      const aw = bo.awards || [];
      html += `<div class="card table-wrap"><h3>US federal contract awards (${bo.days} days)</h3><p class="muted">${bo.awards_count || aw.length} awards, total ${fmtCap(bo.awards_total_usd || 0, false)} (usaspending.gov)</p>
        ${aw.length ? `<table><thead><tr><th>Date</th><th>Agency</th><th class="n">Amount</th><th>Description</th><th></th></tr></thead><tbody>${aw.map((r) => `<tr><td>${esc(r.date || "-")}</td><td>${esc(r.agency || "-")}</td><td class="n up">${fmtCap(r.amount_usd, false)}</td><td>${esc((r.desc || "-").slice(0, 120))}</td><td>${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">Open</a>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">No awards found.</p>`}</div>`;
    }
    p.innerHTML = html;
  } catch (e) { p.innerHTML = head(`Business Orders - ${t}`) + `<p class="down">${esc(e.message)}</p>`; }
}

const LOADERS = {
  Home: renderHome, Overview: renderOverview, Charts: renderCharts, Fundamental: renderFundamental, Technical: renderTechnical,
  Score: renderScore, News: renderNews, "AI Summary": renderAiSummary, Chat: renderChat, Forecast: renderForecast,
  "Top 20": renderTop20, Shareholding: renderShareholding, "Business Orders": renderOrders,
};

// ------------------------------------------------------------ search box
function setupSearch() {
  const q = $("#q"), list = $("#suggest"); let items = [], sel = -1, timer = 0, seq = 0;
  const close = () => { list.hidden = true; sel = -1; q.setAttribute("aria-expanded", "false"); };
  const paint = () => {
    list.innerHTML = items.map((it, i) => `<li role="option" id="sg-${i}" aria-selected="${i === sel}" data-t="${esc(it.ticker)}"><span class="tk">${esc(it.ticker)}</span><span class="nm">${esc(it.name)}</span><span class="tag">${esc(it.exchange || it.region)}</span></li>`).join("");
    list.hidden = !items.length; q.setAttribute("aria-expanded", String(!!items.length));
    if (sel >= 0) q.setAttribute("aria-activedescendant", `sg-${sel}`); else q.removeAttribute("aria-activedescendant");
  };
  q.addEventListener("input", () => {
    clearTimeout(timer); const text = q.value.trim();
    if (text.length < 2) { items = []; paint(); return; }
    timer = setTimeout(async () => {
      const mine = ++seq;
      try { const r = await api(`/api/search?q=${encodeURIComponent(text)}`); if (mine === seq) { items = r; sel = -1; paint(); } } catch { /* search is a convenience */ }
    }, 180);
  });
  q.addEventListener("keydown", (e) => {
    if (list.hidden || !items.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length; paint(); }
    else if (e.key === "Escape") close();
    else if (e.key === "Enter" && sel >= 0) { e.preventDefault(); q.value = items[sel].ticker; close(); analyze(q.value); }
  });
  list.addEventListener("mousedown", (e) => { const li = e.target.closest("li[data-t]"); if (li) { e.preventDefault(); q.value = li.dataset.t; close(); analyze(li.dataset.t); } });
  q.addEventListener("blur", () => setTimeout(close, 150));
  $("#searchForm").addEventListener("submit", (e) => { e.preventDefault(); close(); analyze(q.value); });
  $("#period").addEventListener("change", () => { if (state.ticker) analyze(state.ticker); });
  $("#compare").addEventListener("change", () => { if (state.ticker && state.tab === "Charts") renderCharts(); });
}

// ------------------------------------------------------------ watchlist
const DEFAULT_WL = ["AAPL", "MSFT", "GOOGL", "TSLA", "NVDA"];
const watchlist = () => store.get("watchlist", DEFAULT_WL);
async function renderWatchlist() {
  const wl = watchlist(); const ul = $("#watchlist");
  ul.innerHTML = wl.map((t) => `<li><button class="wl-t" type="button" data-t="${esc(t)}">${esc(t)}</button><span class="wl-p muted" data-p="${esc(t)}">...</span><button class="wl-x" type="button" data-x="${esc(t)}" aria-label="Remove ${esc(t)}">&times;</button></li>`).join("")
    || `<li class="muted">Empty - analyze a stock and press + Add.</li>`;
  if (!wl.length) return;
  try {
    const q = await api(`/api/quotes?symbols=${encodeURIComponent(wl.join(","))}`);
    for (const t of wl) {
      const el = ul.querySelector(`[data-p="${CSS.escape(t)}"]`); if (!el) continue;
      const v = q[t]; el.className = `wl-p ${v ? cls(v.pct ?? 0) : "muted"}`;
      el.textContent = v ? `${cur(t)}${num(v.price)} ${v.pct === null ? "" : signed(v.pct)}` : "--";
    }
  } catch { ul.querySelectorAll(".wl-p").forEach((el) => (el.textContent = "--")); }
}
function setupWatchlist() {
  $("#watchlist").addEventListener("click", (e) => {
    const t = e.target.closest("[data-t]"); const x = e.target.closest("[data-x]");
    if (x) { store.set("watchlist", watchlist().filter((w) => w !== x.dataset.x)); renderWatchlist(); }
    else if (t) analyze(t.dataset.t);
  });
  $("#wlAdd").onclick = () => {
    if (!state.ticker) { setStatus("Analyze a stock first, then add it."); return; }
    const wl = watchlist(); if (!wl.includes(state.ticker)) { store.set("watchlist", [...wl, state.ticker].slice(0, 50)); renderWatchlist(); }
  };
  $("#wlRefresh").onclick = renderWatchlist;
}

// ------------------------------------------------------------ settings, theme, export
function setupSettings() {
  const dlg = $("#settings");
  $("#settingsBtn").onclick = () => { const ai = aiSettings(); $("#aiProvider").value = ai.provider; $("#aiKey").value = ai.key; $("#aiModel").value = ai.model; dlg.showModal(); };
  $("#saveSettings").onclick = () => {
    store.set("ai", { provider: $("#aiProvider").value, key: $("#aiKey").value.trim(), model: $("#aiModel").value.trim() });
    if (state.ticker) { delete state.loaded["AI Summary"]; if (state.tab === "AI Summary") selectTab("AI Summary"); }
  };
  $("#themeBtn").onclick = () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next; store.set("theme", next);
    if (state.tab === "Charts" || state.tab === "Forecast") LOADERS[state.tab]();   // charts read the theme colours
  };
  $("#exportBackup").onclick = () => {
    const ai = aiSettings();
    download(`stock_analyzer_web_backup_${new Date().toISOString().slice(0, 10)}.json`, JSON.stringify({
      app: "DR. NILESH SHAH - STOCK ANALYZER (web)", exported_at: new Date().toISOString(),
      watchlist: watchlist(), settings: { provider: ai.provider, model: ai.model, theme: document.documentElement.dataset.theme },
    }, null, 2), "application/json");
  };
  $("#importBackup").onchange = async (e) => {
    const f = e.target.files[0]; e.target.value = ""; if (!f) return;
    try {
      const b = JSON.parse(await f.text());
      if (!b || !Array.isArray(b.watchlist)) throw new Error("not a backup file");
      // a file from anywhere: keep real tickers only
      const wl = [...new Set(b.watchlist.filter((t) => typeof t === "string").map((t) => t.trim().toUpperCase()).filter((t) => TICKER_RE.test(t)))].slice(0, 50);
      store.set("watchlist", wl);
      const s = b.settings || {}; const ai = aiSettings();
      store.set("ai", { provider: ["local", "openai", "gemini"].includes(s.provider) ? s.provider : ai.provider, key: ai.key, model: typeof s.model === "string" ? s.model.slice(0, 80) : ai.model });
      if (s.theme === "light" || s.theme === "dark") { document.documentElement.dataset.theme = s.theme; store.set("theme", s.theme); }
      renderWatchlist(); dlg.close(); setStatus(`Backup imported: ${wl.length} watchlist stocks.`);
    } catch (err) { setStatus(`Import failed: ${err.message}`, true); }
  };
  $("#csvBtn").onclick = () => {
    const s = state.stock; if (!s) return; const c = s.chart;
    download(`${s.ticker}_prices.csv`, ["Date,Open,High,Low,Close,Volume", ...c.t.map((d, i) => [d, c.o[i], c.h[i], c.l[i], c.c[i], c.v[i]].map(csvCell).join(","))].join("\n"), "text/csv");
  };
}

// ------------------------------------------------------------ start
buildTabs(); setupSearch(); setupWatchlist(); setupSettings();
api("/api/health").then((h) => ($("#ver").textContent = `v${h.version}`)).catch(() => {});
renderWatchlist();
setInterval(tickClocks, 1000);
const start = new URLSearchParams(location.search).get("t");
selectTab("Home");
if (start && TICKER_RE.test(start.toUpperCase())) analyze(start);
