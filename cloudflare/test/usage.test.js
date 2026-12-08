import test from "node:test";
import assert from "node:assert/strict";
import { buildProjectEta, usageSummary } from "../src/usage.js";

test("project ETA labels estimates as partial and excludes an unmeasured render", () => {
  const eta = buildProjectEta({
    production: {
      target_scene_count: 10,
      scenes: [
        { scene: 1, image_prompt: "one", drive_file_id: "d1", qc: { status: "passed" } },
        { scene: 2, image_prompt: "two" }
      ]
    },
    render: { status: "not_queued" }
  });
  assert.match(eta.label, /Partial stage estimate/);
  assert.match(eta.label, /render\/publish excluded/);
  assert.ok(eta.lines.some((line) => line.includes("Scene prompts: 8 left")));
  assert.ok(eta.lines.some((line) => line.includes("QC-passed scene images: 9 left")));
  assert.ok(eta.lines.some((line) => line.includes("Final render: not started")));
});

test("project ETA does not invent a total when no measurable work remains", () => {
  const eta = buildProjectEta({ production: { scenes: [] }, render: { status: "not_queued" } });
  assert.match(eta.label, /Not enough live timing data/);
});

test("daily resource report distinguishes image request cap from unavailable Neuron balance", async () => {
  const env = {
    DB: {
      prepare(sql) {
        return {
          bind() {
            return {
              async first() {
                if (sql.includes("ai_image_daily_usage")) return { image_count: 12 };
                return { calls: 3, input_tokens: 100, output_tokens: 50, total_tokens: 150 };
              },
              async all() {
                if (sql.includes("ai_provider_health")) return { results: [{ provider: "gemini", last_status: "success", last_error: null }] };
                if (sql.includes("GROUP BY model")) return { results: [{ model: "gemini:flash", status: "success", calls: 2, total_tokens: 80 }] };
                return { results: [{ user_id: "system", calls: 2, total_tokens: 80 }] };
              }
            };
          },
          async first() { return { calls: 3, input_tokens: 100, output_tokens: 50, total_tokens: 150 }; },
          async all() {
            if (sql.includes("ai_provider_health")) return { results: [{ provider: "gemini", last_status: "success", last_error: null }] };
            if (sql.includes("GROUP BY model")) return { results: [{ model: "gemini:flash", status: "success", calls: 2, total_tokens: 80 }] };
            return { results: [{ user_id: "system", calls: 2, total_tokens: 80 }] };
          }
        };
      }
    }
  };
  const report = await usageSummary(env, new Date("2026-12-09T00:00:00.000Z"), { includeUsers: false });
  assert.match(report, /12\/100 requests used/);
  assert.match(report, /not Neuron count/);
  assert.match(report, /exact consumed\/remaining balance is not exposed/);
  assert.match(report, /gemini:flash/);
  assert.match(report, /Hidden in project reports/);
});
