from datetime import datetime, timezone

import pytest

from services.india_trends import parse_google_trends_rss, rank_india_trends


RSS = """<?xml version="1.0"?>
<rss xmlns:ht="https://trends.google.com/trending/rss"><channel>
  <item>
    <title>India cricket</title>
    <pubDate>Tue, 09 Dec 2026 05:00:00 GMT</pubDate>
    <ht:approx_traffic>500K+</ht:approx_traffic>
    <ht:news_item><ht:news_item_title>Match report</ht:news_item_title><ht:news_item_url>https://example.com/match</ht:news_item_url><ht:news_item_source>Example</ht:news_item_source></ht:news_item>
  </item>
  <item><title>AI India</title><pubDate>Tue, 09 Dec 2026 04:00:00 GMT</pubDate><ht:approx_traffic>20K+</ht:approx_traffic></item>
  <item><title></title></item>
</channel></rss>"""


def test_parse_google_trends_rss_keeps_provenance_and_evidence():
    observed = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    items = parse_google_trends_rss(RSS, observed_at=observed)
    assert len(items) == 2
    assert items[0]["topic"] == "India cricket"
    assert items[0]["source"] == "Google Trends Trending Now"
    assert items[0]["region"] == "IN"
    assert items[0]["observed_at"] == observed.isoformat()
    assert items[0]["traffic_rank_proxy"] == 500000
    assert items[0]["news_evidence"][0]["url"] == "https://example.com/match"


def test_rank_deduplicates_and_returns_fewer_than_limit_without_fabricating():
    base = {
        "source_url": "https://trends.google.com/trending/rss?geo=IN",
        "observed_at": "2026-12-09T06:00:00+00:00",
        "traffic_rank_proxy": 1000,
    }
    items = [
        {**base, "topic": "India Cricket"},
        {**base, "topic": "india cricket", "traffic_rank_proxy": 2000},
        {**base, "topic": "AI India", "traffic_rank_proxy": 500},
        {"topic": "Missing source", "observed_at": base["observed_at"]},
    ]
    ranked = rank_india_trends(items, limit=5)
    assert [item["topic"] for item in ranked] == ["india cricket", "AI India"]
    assert [item["rank"] for item in ranked] == [1, 2]


def test_rank_requires_http_source_and_observation_timestamp():
    ranked = rank_india_trends([
        {"topic": "No source", "source_url": "file:///tmp/feed", "observed_at": "now"},
        {"topic": "No timestamp", "source_url": "https://example.com/feed"},
    ])
    assert ranked == []


def test_rank_rejects_invalid_limit():
    with pytest.raises(ValueError):
        rank_india_trends([], limit=0)
