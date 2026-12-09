import test from "node:test";
import assert from "node:assert/strict";
import { enqueueComfyuiSceneJobs } from "./comfyui_queue.js";

test("enqueue persists the locked character prompt and private reference IDs", async () => {
  const statements = [];
  const env = {
    COMFYUI_WORKER_TOKEN: "configured",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            statements.push({ sql, values });
            return {
              run: async () => ({ meta: { changes: 1 } }),
              first: async () => ({ pending: 1, failed: 0, total: 1 })
            };
          }
        };
      }
    }
  };
  const project = {
    project_id: "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6",
    owner_user_id: "123456",
    production: {
      character_bible: {
        visual_style: "premium 2D anime film",
        characters: [{
          id: "lead", name: "Aarohi", face_and_hair: "long black hair",
          fixed_costume: "red shawl"
        }]
      },
      character_assets: {
        lead: { reference_preview: { drive_file_id: "drive_reference_123456" } }
      }
    }
  };
  const scenes = [{
    scene: 1, characters: ["lead"], location: "abandoned college",
    image_prompt: "Aarohi enters the corridor at night."
  }];
  const result = await enqueueComfyuiSceneJobs(env, project, scenes);
  assert.deepEqual(result, { inserted: 1, pending: 1, failed: 0, total: 1 });
  const insert = statements[0];
  assert.match(insert.sql, /INSERT OR IGNORE INTO comfyui_scene_jobs/);
  assert.match(insert.values[4], /premium 2D anime film/);
  assert.match(insert.values[4], /long black hair/);
  assert.match(insert.values[4], /abandoned college/);
  assert.deepEqual(JSON.parse(insert.values[5]), ["drive_reference_123456"]);
});

test("enqueue rejects scenes without an approved prompt", async () => {
  const env = {
    COMFYUI_WORKER_TOKEN: "configured",
    DB: { prepare() { throw new Error("database should not be reached"); } }
  };
  const project = { project_id: "project_1234567890123456", owner_user_id: "123" };
  await assert.rejects(
    enqueueComfyuiSceneJobs(env, project, [{ scene: 1, image_prompt: "" }]),
    /no approved image prompt/
  );
});
