import test from "node:test";
import assert from "node:assert/strict";
import { updateTelegramProductionProgress } from "../src/telegram.js";

function mockEnv() {
  const project = {
    project_id: "status-test",
    topic: "Test story",
    telegram_status: { chat_id: 123, message_id: 55 }
  };
  const edits = [];
  const env = {
    TELEGRAM_BOT_TOKEN: "test-token",
    DB: {
      prepare(sql) {
        return {
          bind(...args) {
            return {
              async first() {
                if (sql.includes("FROM callback_refs")) return { project_id: project.project_id };
                if (sql.includes("FROM projects")) return { project_json: JSON.stringify(project) };
                return null;
              },
              async run() {
                if (sql.startsWith("UPDATE projects SET project_json")) {
                  Object.assign(project, JSON.parse(args[0]));
                }
                return {};
              }
            };
          }
        };
      }
    }
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (_url, options) => {
    const payload = JSON.parse(options.body);
    edits.push(payload);
    return {
      ok: true,
      async json() { return { ok: true, result: { message_id: 55 } }; }
    };
  };
  return { env, project, edits, restore() { globalThis.fetch = originalFetch; } };
}

test("Telegram live status marks provider cooldown as waiting, not stopped", async () => {
  const mock = mockEnv();
  const update = {
    callback_query: {
      message: { chat: { id: 123 }, message_id: 55 },
      data: "approve:project-ref"
    }
  };
  try {
    await updateTelegramProductionProgress(
      mock.env,
      update,
      "🟡 WAITING FOR FREE AI PROVIDER — automatic retry is scheduled. Saved checkpoints will be reused."
    );
    assert.equal(mock.edits.length, 1);
    assert.ok(mock.edits[0].text.includes("🟡 WAITING"));
    assert.ok(mock.edits[0].text.includes("automatic retry is scheduled"));
    assert.equal(mock.project.telegram_status.state, "🟡 WAITING");
  } finally {
    mock.restore();
  }
});

test("Telegram production status shows only current work and replaces it at the next stage", async () => {
  const mock = mockEnv();
  const update = {
    callback_query: {
      message: { chat: { id: 123 }, message_id: 55 },
      data: "approve:project-ref"
    }
  };
  try {
    await updateTelegramProductionProgress(mock.env, update, "Scene prompts complete: 80/80");
    assert.equal(mock.edits.length, 1);
    assert.ok(mock.edits[0].text.includes("CURRENT WORK\nScene prompts complete: 80/80"));
    assert.ok(!/Images:|Character rigs:|Video render:/.test(mock.edits[0].text));
    assert.equal(mock.project.telegram_status.current_work, "Scene prompts complete: 80/80");

    await updateTelegramProductionProgress(mock.env, update, "Image QC: checking scene 1/80");
    assert.equal(mock.edits.length, 2);
    assert.ok(mock.edits[1].text.includes("CURRENT WORK\nImage QC: checking scene 1/80"));
    assert.ok(!mock.edits[1].text.includes("Scene prompts complete"));
    assert.equal(mock.project.telegram_status.current_work, "Image QC: checking scene 1/80");
  } finally {
    mock.restore();
  }
});


test("Telegram status distinguishes structurally saved scene images from visual QC status", async () => {
  const mock = mockEnv();
  mock.project.production = {
    target_scene_count: 3,
    scenes: [
      { scene: 1, image_prompt: "one", drive_file_id: "drive-1", qc: { status: "passed", review_mode: "vision_ai" } },
      { scene: 2, image_prompt: "two", image_file_id: "telegram-2", qc: { status: "pending" } },
      { scene: 3, image_prompt: "three", source_image_checkpoint: { drive_file_id: "drive-3" }, qc: { status: "pending" } }
    ]
  };
  const update = {
    callback_query: {
      message: { chat: { id: 123 }, message_id: 55 },
      data: "approve:project-ref"
    }
  };
  try {
    await updateTelegramProductionProgress(mock.env, update, "Image checkpoint audit");
    const statusText = mock.edits[0].text;
    assert.ok(statusText.includes("Scene images structurally saved — 1/3"));
    assert.ok(statusText.includes("Visual QC — passed: 1, deferred: 0, pending: 2 | Private Drive: 2, Telegram: 1"));
  } finally {
    mock.restore();
  }
});
