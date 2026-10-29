"""Cloud AI (OpenAI / Gemini) calls and the local finance-headline sentiment engine."""
from __future__ import annotations
import re
from stock_analyzer.storage import SettingsManager

# ---------- AI ----------
def llm_complete(settings, system, prompt, max_tokens=1024):
    """One call to the configured cloud AI provider -> text. Used by both the
    AI Summary and the Chat tab. Raises on a missing key / API error / empty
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
