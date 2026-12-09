import test from "node:test";
import assert from "node:assert/strict";
import { parseIndiaTrendsRss, rankIndiaTrends, fetchIndiaTopTrends } from "../src/india_trends.js";

const rss = `<?xml version="1.0"?>
<rss xmlns:ht="https://trends.google.com/trending/rss"><channel>
  <item>
    <title>India Cricket &amp; Sports</title>
    <pubDate>Tue, 09 Dec 2026 05:00:00 GMT</pubDate>
    <ht:approx_traffic>500K+</ht:approx_traffic>
    <ht:news_item><ht:news_item_title>Match report</ht:news_item_title><ht:news_item_url>https://example.com/match</ht:news_item_url><ht:news_item_source>Example</ht:news_item_source></ht:news_item>
  </item>
  <item><title>AI India</title><pubDate>Tue, 09 Dec 2026 04:00:00 GMT</pubDate><ht:approx_traffic>20K+</ht:approx_traffic></item>
  <item><title></title></item>
</channel></rss>`;

test("parses RSS topics with timestamps, traffic labels and linked news evidence", () => {
  const observed = "2026-12-09T06:00:00.000Z";
  const items = parseIndiaTrendsRss(rss, observed);
  assert.equal(items.length, 2);
  assert.equal(items[0].topic, "India Cricket & Sports");
  assert.equal(items[0].traffic_rank_proxy, 500000);
  assert.equal(items[0].observed_at, observed);
  assert.equal(items[0].news_evidence[0].url, "https://example.com/match");
});

test("ranks only unique, provenance-backed topics and never fabricates missing slots", () => {
  const base = { source_url: "https://example.com/feed", observed_at: "2026-12-09T06:00:00Z" };
  const ranked = rankIndiaTrends([
    { ...base, topic: "India cricket", traffic_rank_proxy: 100 },
    { ...base, topic: "INDIA CRICKET", traffic_rank_proxy: 500 },
    { ...base, topic: "AI India", traffic_rank_proxy: 20 },
    { topic: "No provenance", traffic_rank_proxy: 999 }
  ], 5);
  assert.deepEqual(ranked.map((item) => item.topic), ["INDIA CRICKET", "AI India"]);
  assert.deepEqual(ranked.map((item) => item.rank), [1, 2]);
});

test("rejects unsafe evidence URLs and invalid limits", () => {
  assert.deepEqual(rankIndiaTrends([
    { topic: "Bad URL", source_url: "file:///tmp/feed", observed_at: "2026-12-09T06:00:00Z" }
  ]), []);
  assert.throws(() => rankIndiaTrends([], 0), /positive integer/);
});

test("fetch adapter reports HTTP failures instead of returning an empty trend list", async () => {
  await assert.rejects(
    fetchIndiaTopTrends({ fetchImpl: async () => new Response("unavailable", { status: 503 }) }),
    /HTTP 503/
  );
});


test("D1 migration creates an idempotent daily trend run ledger", async () => {
  const { readFile } = await import("node:fs/promises");
  const sql = await readFile(new URL("../migrations/9999_daily_india_trend_runs.sql", import.meta.url), "utf8");
  assert.match(sql, /CREATE TABLE IF NOT EXISTS daily_trend_runs/);
  assert.match(sql, /day_key TEXT PRIMARY KEY/);
  assert.match(sql, /run_id TEXT NOT NULL/);
});
