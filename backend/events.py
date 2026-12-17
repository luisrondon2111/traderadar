"""Earnings countdown and real news classifier for TradeRadar."""

from __future__ import annotations

import logging
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import yfinance as yf

logger = logging.getLogger(__name__)

_EARNINGS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_NEWS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_EVENTS_TTL_SEC = 900.0  # 15 minutes


def _classify_headline(title: str) -> str:
    """Classify a headline into a clear Spanish event badge."""
    t = title.lower()
    if any(k in t for k in ("earnings", "quarter", "q1", "q2", "q3", "q4", "revenue", "eps", "guidance", "results")):
        return "Earnings"
    if any(k in t for k in ("fda", "sec ", "lawsuit", "antitrust", "regulator", "doj", "ftc", "trial", "approval")):
        return "Regulatorio/FDA"
    if any(k in t for k in ("upgrade", "downgrade", "price target", "rating", "analyst", "morgan", "goldman", "jpmorgan")):
        return "Analistas"
    if any(k in t for k in ("acquire", "acquisition", "merger", "deal", "launch", "ai ", "chip", "contract", "partnership")):
        return "Producto/M&A"
    if any(k in t for k in ("fed", "rate", "inflation", "cpi", "tariff", "treasury", "jobs", "macro")):
        return "Macro"
    return "Noticias"


def get_earnings_info(symbol: str) -> dict[str, Any]:
    """Fetch upcoming earnings date and countdown days safely (cached 15 min)."""
    sym = symbol.strip().upper()
    now = time.time()
    cached = _EARNINGS_CACHE.get(sym)
    if cached and (now - cached[0]) < _EVENTS_TTL_SEC:
        return cached[1]

    today = datetime.now(timezone.utc).date()
    next_date_str: str | None = None
    days_until: int | None = None

    try:
        tk = yf.Ticker(sym)
        cal = tk.calendar
        candidates: list[Any] = []
        if isinstance(cal, dict):
            raw_ed = cal.get("Earnings Date")
            if isinstance(raw_ed, list):
                candidates.extend(raw_ed)
            elif raw_ed is not None:
                candidates.append(raw_ed)
        elif hasattr(cal, "empty") and not cal.empty:
            if "Earnings Date" in cal.index:
                candidates.extend(list(cal.loc["Earnings Date"].values))

        future_dates = []
        for c in candidates:
            if c is None:
                continue
            try:
                if hasattr(c, "date"):
                    d = c.date()
                else:
                    d = datetime.fromisoformat(str(c)[:10]).date()
                if d >= today:
                    future_dates.append(d)
            except Exception:
                continue

        if future_dates:
            chosen = min(future_dates)
            next_date_str = chosen.isoformat()
            days_until = (chosen - today).days
    except Exception as exc:
        logger.debug("Earnings fetch skipped for %s: %s", sym, exc)

    res = {
        "earnings_date": next_date_str,
        "earnings_days": days_until,
        "earnings_warning": (days_until is not None and 0 <= days_until <= 7),
    }
    _EARNINGS_CACHE[sym] = (now, res)
    return res


def _fetch_google_news_rss(symbol: str, limit: int = 8) -> list[dict[str, Any]]:
    """Fallback public RSS news reader when Yahoo returns empty headlines."""
    url = f"https://news.google.com/rss/search?q={symbol}+stock&hl=en-US&gl=US&ceid=US:en"
    req = urllib.request.Request(url, headers={"User-Agent": "TradeRadar/1.0"})
    items: list[dict[str, Any]] = []
    with urllib.request.urlopen(req, timeout=6) as resp:
        xml_bytes = resp.read()
    root = ET.fromstring(xml_bytes)
    for item in root.findall("./channel/item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        src_el = item.find("source")
        publisher = src_el.text.strip() if src_el is not None and src_el.text else "Google News"
        if title:
            items.append(
                {
                    "title": title,
                    "publisher": publisher,
                    "link": link,
                    "published_at": pub,
                    "category": _classify_headline(title),
                }
            )
    return items


def get_ticker_events(symbol: str) -> dict[str, Any]:
    """Return earnings countdown and recent classified news for a US ticker."""
    sym = symbol.strip().upper()
    now = time.time()
    cached = _NEWS_CACHE.get(sym)
    if cached and (now - cached[0]) < _EVENTS_TTL_SEC:
        return cached[1]

    earnings = get_earnings_info(sym)
    news_items: list[dict[str, Any]] = []

    try:
        raw_news = yf.Ticker(sym).news or []
        for entry in raw_news[:10]:
            if not isinstance(entry, dict):
                continue
            # Handle both yfinance >=0.2.50 nested 'content' and legacy flat dicts
            if isinstance(entry.get("content"), dict):
                c = entry["content"]
                title = (c.get("title") or "").strip()
                provider = c.get("provider") or {}
                publisher = (provider.get("displayName") or "Yahoo Finance").strip()
                canon = c.get("canonicalUrl") or c.get("clickThroughUrl") or {}
                link = (canon.get("url") or "").strip()
                pub_at = (c.get("pubDate") or "").strip()
            else:
                title = (entry.get("title") or "").strip()
                publisher = (entry.get("publisher") or "Yahoo Finance").strip()
                link = (entry.get("link") or "").strip()
                ts = entry.get("providerPublishTime")
                pub_at = (
                    datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                    if isinstance(ts, (int, float))
                    else ""
                )
            if title:
                news_items.append(
                    {
                        "title": title,
                        "publisher": publisher,
                        "link": link,
                        "published_at": pub_at,
                        "category": _classify_headline(title),
                    }
                )
    except Exception as exc:
        logger.debug("Yahoo news fetch error for %s: %s", sym, exc)

    if not news_items:
        try:
            news_items = _fetch_google_news_rss(sym, limit=8)
        except Exception as exc:
            logger.debug("Google RSS fallback failed for %s: %s", sym, exc)

    payload = {
        "ticker": sym,
        **earnings,
        "news": news_items,
    }
    _NEWS_CACHE[sym] = (now, payload)
    return payload
