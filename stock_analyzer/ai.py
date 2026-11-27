"""Cloud AI (OpenAI / Gemini) calls, the AI Summary brief and the local finance-headline sentiment engine."""
from __future__ import annotations
import re
import pandas as pd
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.storage import SettingsManager

# ---------- AI ----------
def llm_complete(settings, system, prompt, max_tokens=1024):
    """One call to the configured cloud AI provider -> text. Used by the AI
    Summary. Raises on a missing key / API error / empty
    reply so callers can fall back to the local engine.
    OpenAI: max_completion_tokens and the default temperature - newer models
    reject 'max_tokens' and non-default temperatures. Gemini: the current
    google-genai SDK; the retired google-generativeai one only if it's all
    that is installed."""
    provider = (settings or {}).get("ai_provider", "local")
    if provider == "openai":
        key = settings.get("openai_key")
        if not key:
            raise ValueError("OpenAI API key missing (Settings)")
        from openai import OpenAI
        resp = OpenAI(api_key=key).chat.completions.create(
            model=settings.get("openai_model") or SettingsManager.DEFAULTS["openai_model"],
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            max_completion_tokens=max_tokens)
        text = (resp.choices[0].message.content or "").strip()
    elif provider == "gemini":
        key = settings.get("gemini_key")
        if not key:
            raise ValueError("Gemini API key missing (Settings)")
        model = settings.get("gemini_model") or SettingsManager.DEFAULTS["gemini_model"]
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            genai = None
        if genai is not None:
            resp = genai.Client(api_key=key).models.generate_content(
                model=model, contents=prompt,
                config=types.GenerateContentConfig(system_instruction=system,
                                                   max_output_tokens=max_tokens))
            text = (resp.text or "").strip()
        else:
            import google.generativeai as legacy   # support ended - fallback only
            legacy.configure(api_key=key)
            text = (legacy.GenerativeModel(model, system_instruction=system)
                    .generate_content(prompt).text or "").strip()
    else:
        raise ValueError("no cloud AI provider selected")
    if not text:
        raise RuntimeError("the model returned no text - try another model name in Settings")
    return text

class AISummarizer:
    # Finance-headline lexicon (in the spirit of Loughran-McDonald): only words
    # and phrases that are sentiment-bearing IN HEADLINES. Ambiguous general
    # words are left out on purpose - 'up', 'high', 'cut', 'risk', 'deal',
    # 'buy' fooled the old counter ('rate cut', 'high costs', 'buyout probe').
    POS_PHRASES = ("beats estimates", "beat estimates", "tops estimates", "above estimates",
                   "better than expected", "better-than-expected", "raises guidance", "raised guidance",
                   "raises outlook", "raises forecast", "record high", "all-time high", "record revenue",
                   "record profit", "price target raised", "raises price target", "upgraded to buy",
                   "upgrade to buy", "strong demand", "wins contract", "bags order", "order win",
                   "dividend hike", "raises dividend", "share buyback", "buyback")
    NEG_PHRASES = ("misses estimates", "missed estimates", "below estimates", "worse than expected",
                   "worse-than-expected", "cuts guidance", "cut guidance", "lowers guidance",
                   "lowered guidance", "cuts outlook", "cuts forecast", "price target cut",
                   "cuts price target", "lowers price target", "downgraded to sell", "downgrade to sell",
                   "52-week low", "profit warning", "going concern", "class action", "sec probe")
    POSITIVE_WORDS = {"beat", "beats", "surge", "surges", "surged", "soar", "soars", "soared",
                      "rally", "rallies", "rallied", "jump", "jumps", "jumped", "gain", "gains", "gained",
                      "climb", "climbs", "climbed", "outperform", "outperforms", "upgrade", "upgrades",
                      "upgraded", "bullish", "record", "strong", "stronger", "robust", "profitable",
                      "growth", "grows", "grew", "expands", "expansion", "wins", "won", "approval",
                      "approved", "approves", "breakthrough", "boost", "boosts", "boosted", "rebound",
                      "rebounds", "rebounded", "optimistic", "upbeat", "exceeds", "exceeded",
                      "accelerates", "outpaces"}
    NEGATIVE_WORDS = {"miss", "misses", "missed", "plunge", "plunges", "plunged", "tumble", "tumbles",
                      "tumbled", "slump", "slumps", "slumped", "crash", "crashes", "crashed", "sink",
                      "sinks", "sank", "slide", "slides", "slid", "fall", "falls", "fell", "drop", "drops",
                      "dropped", "decline", "declines", "declined", "weak", "weaker", "weakness", "loss",
                      "losses", "downgrade", "downgrades", "downgraded", "bearish", "underperform",
                      "underperforms", "layoff", "layoffs", "lawsuit", "sued", "fined", "penalty", "probe",
                      "investigation", "recall", "recalls", "fraud", "bankruptcy", "default", "defaults",
                      "warns", "halted", "delisted", "resigns", "slowdown", "disappoint", "disappoints",
                      "disappointing", "concerns", "fears", "selloff", "sell-off", "scandal", "subpoena"}
    NEGATORS = {"not", "no", "never", "without", "fails", "failed", "unable"}
    @staticmethod
    def headline_sentiment(title):
        """(positive points, negative points) for one headline: phrases count
        double, and a negator in the 2 words before a sentiment word flips it
        ('no growth', 'fails to beat')."""
        t = " " + str(title or "").lower() + " "
        pos = neg = 0
        def negated(before):
            return any(x in AISummarizer.NEGATORS for x in re.findall(r"[a-z][a-z'\-]*", before)[-2:])
        for phrases, sign in ((AISummarizer.POS_PHRASES, 1), (AISummarizer.NEG_PHRASES, -1)):
            for ph in phrases:
                i = t.find(ph)
                while i >= 0:
                    s = -sign if negated(t[:i]) else sign   # 'fails to beat estimates'
                    if s > 0:
                        pos += 2
                    else:
                        neg += 2
                    t = t[:i] + " " + t[i + len(ph):]
                    i = t.find(ph)
        toks = re.findall(r"[a-z][a-z'\-]*", t)
        for i, w in enumerate(toks):
            s = 1 if w in AISummarizer.POSITIVE_WORDS else -1 if w in AISummarizer.NEGATIVE_WORDS else 0
            if not s:
                continue
            if any(x in AISummarizer.NEGATORS for x in toks[max(0, i - 2):i]):
                s = -s
            if s > 0:
                pos += 1
            else:
                neg += 1
        return pos, neg
    @staticmethod
    def summarize(ticker, news, price_change_pct, settings):
        provider = settings.get("ai_provider", "local")
        if not news:
            return "No recent news articles found."
        if provider in ("openai", "gemini") and settings.get(f"{provider}_key"):
            headlines = "\n".join(f"- {n.get('title', '')}" for n in news[:12])
            move = f"{price_change_pct:+.2f}% today" if price_change_pct is not None else "price change unknown"
            prompt = (f"Stock {ticker} ({move}).\nRecent headlines:\n{headlines}\n\n"
                      "Summarise the news mood, the 3 main drivers and 1 key risk in under 150 words. "
                      "Stay neutral - no buy/sell/hold recommendation.")
            try:
                return llm_complete(settings, "You are a concise, neutral financial news summariser.", prompt)
            except Exception as e:
                name = "OpenAI" if provider == "openai" else "Gemini"
                return (f"{name} error: {e}\n\nFalling back to the local engine...\n\n"
                        + AISummarizer._local(ticker, news, price_change_pct))
        return AISummarizer._local(ticker, news, price_change_pct)
    @staticmethod
    def _local(ticker, news, price_change_pct):
        scored = []
        for n in news[:15]:
            pos, neg = AISummarizer.headline_sentiment(n.get("title"))
            scored.append({"title": n.get("title", ""), "pub": n.get("publisher", ""),
                           "sent": pos - neg, "pos": pos, "neg": neg})
        total_pos = sum(s["pos"] for s in scored)
        total_neg = sum(s["neg"] for s in scored)
        net = total_pos - total_neg
        if net >= 4:
            mood = "STRONGLY POSITIVE"
        elif net >= 1:
            mood = "Mildly Positive"
        elif net <= -4:
            mood = "STRONGLY NEGATIVE"
        elif net <= -1:
            mood = "Mildly Negative"
        else:
            mood = "Neutral / Mixed"
        price_note = ""
        if price_change_pct is not None:
            if price_change_pct > 1:
                price_note = f"Today price is UP {price_change_pct:+.2f}%."
            elif price_change_pct < -1:
                price_note = f"Today price is DOWN {price_change_pct:+.2f}%."
            else:
                price_note = f"Today price is flat ({price_change_pct:+.2f}%)."
        scored.sort(key=lambda x: abs(x["sent"]), reverse=True)
        top = [s for s in scored if s["sent"] != 0][:3]
        if not top:
            top = scored[:3]
        out = [f"NEWS SENTIMENT -- {ticker} (local engine)", "=" * 50,
               f"OVERALL NEWS MOOD:  {mood}",
               f"Sentiment Score: {net:+d}  (+{total_pos} positive  vs -{total_neg} negative)",
               price_note, "", "MOST IMPACTFUL HEADLINES:"]
        for i, s in enumerate(top, 1):
            arrow = "UP" if s["sent"] > 0 else "DOWN" if s["sent"] < 0 else "-"
            out.append(f"  {i}. [{arrow}] {s['title']}")
            out.append(f"     -- {s['pub']}")
        out.extend(["", "Automated headline analysis - not investment advice."])
        return "\n".join(out)

def _tone(points):
    """Detail points (0-10 scale; losses go negative) -> up / flat / down."""
    return "up" if points >= 8 else "flat" if points >= 5 else "down"

def _band_tone(v):
    return "up" if v >= 60 else "flat" if v >= 40 else "down"

def stock_brief(ticker, info, data, news, scores, price_change_pct=None):
    """The AI Summary tab in plain words, built from the numbers the other tabs
    already show: {"overall", "rating", "headline", "sections": [{"title",
    "items": [{"text", "tone"}]}]}; tone is up / flat / down."""
    from stock_analyzer.pipeline import rating_for   # pipeline -> scoring -> ai: import late
    from stock_analyzer.utils import _clean_price_frame
    info, news = info or {}, news or []
    overall = float(scores["overall"])
    rating = rating_for(overall)[0]
    n, o = scores.get("n"), scores.get("o")
    parts = [("Fundamentals", scores["f_used"]), ("Technical", scores["t"][2]), ("Momentum", scores["m"][2]),
             ("Risk (safety)", scores["r"][2]), ("Beta", scores["b"][2])]
    parts += [("News", n[0])] if n else []
    parts += [("Ownership", o[0])] if o else []

    def item(text, tone="flat"):
        return {"text": text, "tone": tone}

    sections = []
    glance = [item(f"Overall score {overall:.0f} out of 100 - {rating}", _band_tone(overall))]
    best = [f"{k} {v:.0f}" for k, v in sorted(parts, key=lambda p: -p[1]) if v >= 60][:3]
    weak = [f"{k} {v:.0f}" for k, v in sorted(parts, key=lambda p: p[1]) if v < 40][:3]
    if best:
        glance.append(item("Strongest parts: " + ", ".join(best), "up"))
    glance.append(item("Weakest parts: " + ", ".join(weak), "down") if weak
                  else item("No weak spots - every part scores 40 or more", "up"))
    cov = scores["f"][4]
    if cov < 0.6:
        glance.append(item(f"Only {cov:.0%} of the company figures were available, so Fundamentals counts for less"))
    sections.append({"title": "Score at a glance", "items": glance})

    closes = _clean_price_frame(data)["Close"].dropna() if data is not None and len(data) else pd.Series(dtype=float)
    trend, ret3m = [], None
    if price_change_pct is not None:
        trend.append(item(f"Today: {price_change_pct:+.2f}%",
                          "up" if price_change_pct > 0.5 else "down" if price_change_pct < -0.5 else "flat"))
    last = float(closes.iloc[-1]) if len(closes) else None
    for label, bars in (("1 month", 21), ("3 months", 63), ("1 year", 252)):
        if len(closes) > bars:
            r = last / float(closes.iloc[-1 - bars]) - 1
            if bars == 63:
                ret3m = r
            trend.append(item(f"Last {label}: {r * 100:+.1f}%", "up" if r > 0.02 else "down" if r < -0.02 else "flat"))
    if len(closes) >= 60:
        yr = closes.iloc[-252:]
        lo, hi = float(yr.min()), float(yr.max())
        if hi > lo:
            pos = (last - lo) / (hi - lo)
            trend.append(item(f"52-week range {lo:,.2f} to {hi:,.2f}: the price is {pos:.0%} of the way up",
                              "up" if pos >= 0.7 else "down" if pos <= 0.3 else "flat"))
    if len(closes) >= 200:
        gap = last / float(closes.iloc[-200:].mean()) - 1
        trend.append(item(f"{'Above' if gap >= 0 else 'Below'} its 200-day average by {abs(gap) * 100:.1f}% "
                          f"({'long-term uptrend' if gap >= 0 else 'long-term downtrend'})",
                          "up" if gap >= 0 else "down"))
    if len(closes) >= 15:
        rsi = float(TechnicalIndicators.RSI(data).iloc[-1])
        if rsi == rsi:
            what = ("overbought - it has risen fast and may cool off" if rsi > 70 else
                    "oversold - it has fallen fast and may bounce" if rsi < 30 else "neutral")
            trend.append(item(f"RSI {rsi:.0f}: {what}"))
    sections.append({"title": "Price trend", "items": trend or [item("No price history loaded")]})

    val = [item(f"{m}: {v} - {lab}", _tone(s)) for m, v, lab, s in scores["f"][3]][:8]
    sections.append({"title": "Valuation & business quality",
                     "items": val or [item("The data source gave no company figures for this stock")]})

    risks = []
    beta = scores.get("beta")
    if isinstance(beta, (int, float)):
        risks.append(item(f"Beta {beta:.2f}: it tends to move about {beta:.1f}x as much as "
                          f"{scores.get('bench_name') or 'the market'}"))
    risks += [item(f"{m}: {v} - {lab}", _tone(s)) for m, v, lab, s in scores["r"][3]]
    pled = info.get("promoterPledged")
    if isinstance(pled, (int, float)) and pled > 0:
        risks.append(item(f"{pled:.1f}% of the promoter group's shares are pledged (borrowed against)",
                          "down" if pled > 10 else "flat"))
    if weak:
        risks.append(item("Low-scoring parts to watch: " + ", ".join(weak), "down"))
    sections.append({"title": "Risks to know", "items": risks or [item("No risk figures available")]})

    if o:
        sections.append({"title": "Who owns it",
                         "items": [item(f"{m}: {v}" + (f" ({lab})" if lab else ""), _tone(s) if s else "flat")
                                   for m, v, lab, s in o[1]]})

    mood, news_items = "unknown (no recent headlines)", []
    if news:
        scored = []
        for x in news[:15]:
            p, q = AISummarizer.headline_sentiment(x.get("title"))
            scored.append((p - q, x.get("title", ""), x.get("publisher", "")))
        net = sum(s for s, _, _ in scored)
        mood, tone = (("positive", "up") if net >= 2 else ("negative", "down") if net <= -2
                      else ("mixed / neutral", "flat"))
        news_items.append(item(f"Mood: {mood} (net {net:+d} from {len(scored)} headlines)", tone))
        top = sorted([s for s in scored if s[0]], key=lambda s: -abs(s[0]))[:4] or scored[:3]
        news_items += [item(t + (f"  - {pub}" if pub else ""), "up" if s > 0 else "down" if s < 0 else "flat")
                       for s, t, pub in top]
    sections.append({"title": "What the news says", "items": news_items or [item("No recent headlines found")]})

    trend_txt = (f"the price is {'up' if ret3m >= 0 else 'down'} {abs(ret3m) * 100:.1f}% over 3 months"
                 if ret3m is not None else "the 3-month trend is unknown")
    headline = (f"{ticker} scores {overall:.0f}/100 ({rating}): {trend_txt}, and the news mood is {mood}. "
                "A model reading, not investment advice.")
    return {"ticker": ticker, "overall": round(overall, 1), "rating": rating, "headline": headline,
            "sections": sections}

def brief_text(brief):
    """The brief as plain text (the facts handed to the cloud AI)."""
    out = [brief["headline"]]
    for s in brief["sections"]:
        out.append(s["title"].upper() + ":")
        out += ["- " + i["text"] for i in s["items"]]
    return "\n".join(out)

def ai_summary(ticker, info, data, news, scores, price_change_pct, settings):
    """The AI Summary tab: the brief, plus a short write-up from the chosen cloud
    AI when it has its key. {"brief", "ai_text", "ai_error", "engine"}."""
    settings = settings or {}
    brief = stock_brief(ticker, info, data, news, scores, price_change_pct)
    prov = settings.get("ai_provider", "local")
    out = {"brief": brief, "ai_text": None, "ai_error": None, "engine": "local"}
    if prov in ("openai", "gemini") and settings.get(f"{prov}_key"):
        out["engine"] = prov
        try:
            out["ai_text"] = llm_complete(
                settings,
                "You are a careful stock analyst writing for a beginner investor. Use simple everyday "
                "words, describe the evidence neutrally and never give buy, sell or hold advice.",
                "Facts about the stock:\n" + brief_text(brief)
                + "\n\nWrite a summary in under 180 words: what the score says, the main strengths, "
                  "the main risks and what the news is about.", max_tokens=700)
        except Exception as e:
            out["ai_error"] = f"{'OpenAI' if prov == 'openai' else 'Gemini'} error: {e}"
    return out
