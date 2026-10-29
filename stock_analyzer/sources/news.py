"""News headlines: Yahoo, Google News and Bing RSS."""
from __future__ import annotations
import xml.etree.ElementTree as ET
import html
import random
import re
import time
import urllib.request
import urllib.parse
import yfinance as yf
from stock_analyzer.config import HTTP_TIMEOUT, USER_AGENTS
from stock_analyzer.sources.symbols import yahoo_symbol

# ---------- News ----------
class NewsFetcher:
    @staticmethod
    def fetch_url(url, timeout=HTTP_TIMEOUT):
        try:
            ua = random.choice(USER_AGENTS)
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception:
            return None
    @staticmethod
    def parse_google_news(xml_text):
        results = []
        try:
            root = ET.fromstring(xml_text)
            for item in root.findall(".//item")[:20]:
                title_el = item.find("title")
                link_el = item.find("link")
                pub_el = item.find("pubDate")
                source_el = item.find("{http://news.google.com}source")
                if title_el is None or link_el is None:
                    continue
                title = html.unescape(title_el.text or "")
                if " - " in title:
                    parts = title.rsplit(" - ", 1)
                    title = parts[0]
                    g_source = parts[1]
                else:
                    g_source = source_el.text if source_el is not None else "Google News"
                results.append({"title": title, "link": link_el.text or "", "publisher": g_source,
                                "published": pub_el.text if pub_el is not None else "",
                                "source": "Google News"})
        except Exception:
            pass
        return results
    @staticmethod
    def parse_bing_news(xml_text):
        results = []
        try:
            root = ET.fromstring(xml_text)
            for item in root.findall(".//item")[:20]:
                title_el = item.find("title")
                link_el = item.find("link")
                pub_el = item.find("pubDate")
                if title_el is None or link_el is None:
                    continue
                results.append({"title": html.unescape(title_el.text or ""), "link": link_el.text or "",
                                "publisher": "Bing News / MSN",
                                "published": pub_el.text if pub_el is not None else "",
                                "source": "Bing/MSN"})
        except Exception:
            pass
        return results
    @staticmethod
    def get_news(ticker, company_name="", max_articles=25):
        # primary: yfinance
        articles = []
        try:
            stock = yf.Ticker(yahoo_symbol(ticker))   # BSE scrips: Yahoo's scrip-ID symbol
            yf_news = getattr(stock, "news", [])
            for n in yf_news[:15]:
                content = n.get("content", n)
                # clickThroughUrl / provider can be JSON null (Yahoo-hosted
                # stories) - '.get()' on None threw and dropped every Yahoo article
                url_node = content.get("clickThroughUrl") or content.get("canonicalUrl") or {}
                articles.append({"title": content.get("title", "No title"),
                                 "link": url_node.get("url") or content.get("link", ""),
                                 "publisher": (content.get("provider") or {}).get("displayName") or "Yahoo Finance",
                                 "published": content.get("pubDate", ""), "source": "Yahoo"})
        except Exception:
            pass
        if len(articles) >= 8:
            return articles[:max_articles]
        # fallback RSS
        clean_ticker = ticker.split(".")[0]
        has_name = bool(company_name) and company_name.lower() not in ["n/a", clean_ticker.lower()]
        # a numeric BSE scrip code is not a search term - "500325 Reliance
        # Industries stock" found nothing; the Yahoo-style symbol or the name is
        if clean_ticker.isdigit():
            alias = yahoo_symbol(ticker).split(".")[0]
            clean_ticker = "" if alias.isdigit() else alias
        query_parts = [clean_ticker] if clean_ticker else []
        if has_name:
            query_parts.append(" ".join(company_name.split()[:2 if clean_ticker else 3]))
        if not query_parts:
            return articles[:max_articles]
        query_parts.append("stock")
        query = " ".join(query_parts)
        q_enc = urllib.parse.quote(query)
        urls = [
            (f"https://news.google.com/rss/search?q={q_enc}&hl=en-US&gl=US&ceid=US:en", "google"),
            (f"https://www.bing.com/news/search?q={q_enc}&format=rss", "bing"),
        ]
        seen_titles = set(re.sub(r"\W+", "", str(n["title"]).lower())[:60] for n in articles)
        for url, src in urls:
            xml = NewsFetcher.fetch_url(url)
            if not xml:
                continue
            arts = NewsFetcher.parse_google_news(xml) if src == "google" else NewsFetcher.parse_bing_news(xml)
            for a in arts:
                norm_title = re.sub(r"\W+", "", a["title"].lower())[:60]
                if norm_title in seen_titles:
                    continue
                seen_titles.add(norm_title)
                articles.append(a)
                if len(articles) >= max_articles:
                    break
            if len(articles) >= max_articles:
                break
            time.sleep(0.3)
        return articles[:max_articles]
