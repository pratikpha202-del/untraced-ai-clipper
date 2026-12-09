"""Free, provenance-first India trend discovery using Google's public Trends RSS."""
from __future__ import annotations

import email.utils
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

INDIA_TRENDS_RSS = "https://trends.google.com/trending/rss?geo=IN"
USER_AGENT = "UNTRACED-India-Trend-Radar/1.0 (+https://github.com/pratikpha202-del/untraced-ai-clipper)"


def _traffic_score(value: str) -> int:
    """Parse Google's displayed traffic value as a ranking proxy, not search volume."""
    match = re.search(r"(\d[\d,.]*)\s*([KMB])?", value or "", re.I)
    if not match:
        return 0
    try:
        multiplier = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get((match.group(2) or "").upper(), 1)
        return int(float(match.group(1).replace(",", "")) * multiplier)
    except ValueError:
        return 0


def parse_google_trends_rss(xml_text: str, observed_at: datetime | None = None) -> list[dict[str, Any]]:
    """Parse public Google Trends RSS items; missing provenance is rejected."""
    observed = (observed_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    root = ET.fromstring(xml_text)
    results: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        pub_raw = (item.findtext("pubDate") or "").strip()
        source_updated_at = None
        if pub_raw:
            try:
                source_updated_at = email.utils.parsedate_to_datetime(pub_raw).astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError):
                source_updated_at = None
        news = []
        for node in item.findall("{https://trends.google.com/trending/rss}news_item"):
            news_title = (node.findtext("{https://trends.google.com/trending/rss}news_item_title") or "").strip()
            news_url = (node.findtext("{https://trends.google.com/trending/rss}news_item_url") or "").strip()
            news_source = (node.findtext("{https://trends.google.com/trending/rss}news_item_source") or "").strip()
            if news_url and urlparse(news_url).scheme in {"http", "https"}:
                news.append({"title": news_title, "url": news_url, "source": news_source})
        traffic = (item.findtext("{https://trends.google.com/trending/rss}approx_traffic") or "").strip()
        results.append({
            "topic": title,
            "source": "Google Trends Trending Now",
            "source_url": INDIA_TRENDS_RSS,
            "region": "IN",
            "observed_at": observed.isoformat(),
            "source_updated_at": source_updated_at,
            "traffic_label": traffic,
            "traffic_rank_proxy": _traffic_score(traffic),
            "news_evidence": news[:5],
            "confidence": "single_source",
            "availability": "available",
        })
    return results


def rank_india_trends(items: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    """Deduplicate and rank only evidence-backed topics; never invent missing slots."""
    if limit < 1:
        raise ValueError("limit must be positive")
    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        topic = str(item.get("topic", "")).strip()
        source_url = str(item.get("source_url", "")).strip()
        observed_at = str(item.get("observed_at", "")).strip()
        if not topic or not observed_at or urlparse(source_url).scheme not in {"http", "https"}:
            continue
        key = re.sub(r"\W+", " ", topic.casefold()).strip()
        candidate = dict(item)
        candidate["rank_score"] = int(candidate.get("traffic_rank_proxy") or 0)
        if key not in unique or candidate["rank_score"] > unique[key]["rank_score"]:
            unique[key] = candidate
    ranked = sorted(unique.values(), key=lambda row: (row["rank_score"], row["topic"].casefold()), reverse=True)
    for index, item in enumerate(ranked[:limit], start=1):
        item["rank"] = index
    return ranked[:limit]


def fetch_india_top_trends(limit: int = 5, timeout: int = 15) -> list[dict[str, Any]]:
    """Fetch the public India RSS feed. Network errors propagate for honest reporting."""
    import requests

    response = requests.get(
        INDIA_TRENDS_RSS,
        headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml"},
        timeout=timeout,
    )
    response.raise_for_status()
    return rank_india_trends(parse_google_trends_rss(response.text), limit=limit)
