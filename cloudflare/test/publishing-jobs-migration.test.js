import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

test("publishing migration stores encrypted YouTube credentials and idempotent job state", async () => {
  const sql = await readFile(new URL("../migrations/0007_publishing_jobs.sql", import.meta.url), "utf8");
  assert.match(sql, /youtube_publish_oauth_states/);
  assert.match(sql, /youtube_publish_tokens/);
  assert.match(sql, /ciphertext TEXT NOT NULL/);
  assert.match(sql, /publishing_jobs/);
  assert.match(sql, /idempotency_key TEXT NOT NULL UNIQUE/);
  assert.match(sql, /remote_id TEXT/);
  assert.match(sql, /remote_url TEXT/);
});
