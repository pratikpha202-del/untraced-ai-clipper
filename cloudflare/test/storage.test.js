import test from "node:test";
import assert from "node:assert/strict";

test("D1 migration defines durable project, latest-project, and callback tables", async () => {
  const { readFile } = await import("node:fs/promises");
  const sql = await readFile(new URL("../migrations/0001_create_projects.sql", import.meta.url), "utf8");
  assert.match(sql, /CREATE TABLE IF NOT EXISTS projects/);
  assert.match(sql, /CREATE TABLE IF NOT EXISTS user_latest_projects/);
  assert.match(sql, /CREATE TABLE IF NOT EXISTS callback_refs/);
  assert.match(sql, /project_json TEXT NOT NULL/);
});
