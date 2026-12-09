const INDIA_TRENDS_RSS = "https://trends.google.com/trending/rss?geo=IN";

function decodeXml(value) {
  return String(value || "")
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"').replace(/&apos;/g, "'")
    .replace(/&#(\d+);/g, (_, code) => String.fromCodePoint(Number(code)))
    .replace(/&#x([0-9a-f]+);/gi, (_, code) => String.fromCodePoint(parseInt(code, 16)))
    .trim();
}

function tagValue(xml, tag) {
  const match = xml.match(new RegExp("<(?:[A-Za-z0-9_]+:)?" + tag + "\\b[^>]*>([\\s\\S]*?)</(?:[A-Za-z0-9_]+:)?" + tag + "\\s*>", "i"));
  return match ? decodeXml(match[1]) : "";
}

function trafficProxy(label) {
  const match = String(label || "").match(/([\d,.]+)\s*([KMB])?/i);
  if (!match) return 0;
  const value = Number(match[1].replace(/,/g, ""));
  const multiplier = ({ K: 1e3, M: 1e6, B: 1e9 })[String(match[2] || "").toUpperCase()] || 1;
  return Number.isFinite(value) ? Math.round(value * multiplier) : 0;
}

function safeHttpUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) ? url.toString() : "";
  } catch { return ""; }
}

export function parseIndiaTrendsRss(xml, observedAt = new Date().toISOString()) {
  const items = [];
  for (const match of String(xml || "").matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi)) {
    const block = match[1];
    const topic = tagValue(block, "title");
    if (!topic) continue;
    const trafficLabel = tagValue(block, "approx_traffic");
    const pubDate = tagValue(block, "pubDate");
    const newsEvidence = [];
    for (const newsMatch of block.matchAll(/<(?:[A-Za-z0-9_]+:)?news_item\b[^>]*>([\s\S]*?)<\/(?:[A-Za-z0-9_]+:)?news_item\s*>/gi)) {
      const newsBlock = newsMatch[1];
      const url = safeHttpUrl(tagValue(newsBlock, "news_item_url"));
      if (!url) continue;
      newsEvidence.push({
        title: tagValue(newsBlock, "news_item_title"),
        source: tagValue(newsBlock, "news_item_source"),
        url
      });
    }
    items.push({
      topic,
      source: "Google Trends Trending Now",
      source_url: INDIA_TRENDS_RSS,
      region: "IN",
      observed_at: observedAt,
      source_updated_at: Number.isFinite(Date.parse(pubDate)) ? new Date(pubDate).toISOString() : null,
      traffic_label: trafficLabel || null,
      traffic_rank_proxy: trafficProxy(trafficLabel),
      news_evidence: newsEvidence.slice(0, 5),
      confidence: "single_source",
      availability: "available"
    });
  }
  return items;
}

export function rankIndiaTrends(items, limit = 5) {
  if (!Number.isInteger(limit) || limit < 1) throw new Error("limit must be a positive integer");
  const unique = new Map();
  for (const item of items || []) {
    const topic = String(item?.topic || "").trim();
    const sourceUrl = safeHttpUrl(item?.source_url);
    const observedAt = String(item?.observed_at || "").trim();
    if (!topic || !sourceUrl || !Number.isFinite(Date.parse(observedAt))) continue;
    const key = topic.toLocaleLowerCase("en-IN").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    const candidate = { ...item, source_url: sourceUrl, rank_score: Number(item.traffic_rank_proxy) || 0 };
    if (!unique.has(key) || candidate.rank_score > unique.get(key).rank_score) unique.set(key, candidate);
  }
  return [...unique.values()]
    .sort((a, b) => b.rank_score - a.rank_score || a.topic.localeCompare(b.topic))
    .slice(0, limit)
    .map((item, index) => ({ ...item, rank: index + 1 }));
}

export async function fetchIndiaTopTrends({ fetchImpl = fetch, now = new Date(), timeoutMs = 12000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetchImpl(INDIA_TRENDS_RSS, {
      headers: { "User-Agent": "UNTRACED-India-Trend-Radar/1.0", "Accept": "application/rss+xml, application/xml, text/xml" },
      signal: controller.signal
    });
    if (!response.ok) throw new Error("Google Trends RSS returned HTTP " + response.status);
    const xml = await response.text();
    return rankIndiaTrends(parseIndiaTrendsRss(xml, now.toISOString()), 5);
  } finally {
    clearTimeout(timer);
  }
}
