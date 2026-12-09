import test from "node:test";
import assert from "node:assert/strict";
import { enqueueComfyuiSceneJobs, handleComfyuiQueueRequest } from "./comfyui_queue.js";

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


test("character GPU enqueue requires approved project and render-token auth", async () => {
  const statements = [];
  const secret = "test-google-oauth-secret";
  const digest = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + secret)
  );
  const renderToken = [...new Uint8Array(digest)].map((value) => value.toString(16).padStart(2, "0")).join("");
  const project = {
    project_id: "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6",
    owner_user_id: "123456",
    script: { status: "approved" },
    images: { qc: { status: "passed" } },
    production: { scenes: [{ scene: 1, drive_file_id: "drive_scene_123456", qc: { status: "passed" } }] }
  };
  const env = {
    GOOGLE_OAUTH_CLIENT_SECRET: secret,
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            statements.push({ sql, values });
            return {
              run: async () => ({ meta: { changes: 1 } }),
              first: async () => ({ job_id: "ccu_" + "a".repeat(40), status: "queued", error: null })
            };
          }
        };
      }
    }
  };
  const response = await handleComfyuiQueueRequest(new Request(
    "https://worker.test/internal/comfyui/character/enqueue",
    {
      method: "POST",
      headers: { authorization: "Bearer " + renderToken, "content-type": "application/json" },
      body: JSON.stringify({ project_id: project.project_id, payload: { project } })
    }
  ), env);
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.status, "queued");
  assert.match(statements[0].sql, /INSERT INTO comfyui_character_jobs/);
  assert.equal(statements[0].values[1], project.project_id);
  assert.equal(JSON.parse(statements[0].values[3]).project.owner_user_id, "123456");
});

test("character GPU queue refuses unapproved or incomplete scene checkpoints", async () => {
  const secret = "test-google-oauth-secret";
  const digest = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + secret)
  );
  const renderToken = [...new Uint8Array(digest)].map((value) => value.toString(16).padStart(2, "0")).join("");
  const env = {
    GOOGLE_OAUTH_CLIENT_SECRET: secret,
    DB: { prepare() { throw new Error("database should not be reached"); } }
  };
  const project = {
    project_id: "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6",
    owner_user_id: "123456", script: { status: "approved" },
    images: { qc: { status: "passed" } },
    production: { scenes: [{ scene: 1, drive_file_id: "", qc: { status: "pending" } }] }
  };
  const response = await handleComfyuiQueueRequest(new Request(
    "https://worker.test/internal/comfyui/character/enqueue",
    {
      method: "POST",
      headers: { authorization: "Bearer " + renderToken, "content-type": "application/json" },
      body: JSON.stringify({ project_id: project.project_id, payload: { project } })
    }
  ), env);
  assert.equal(response.status, 409);
  assert.equal((await response.json()).error, "scene_images_not_fully_qc_approved");
});


test("worker can safely requeue an orphaned claimed character job without creating a new job", async () => {
  const statements = [];
  const env = {
    COMFYUI_WORKER_TOKEN: "worker-secret",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            statements.push({ sql, values });
            return { run: async () => ({ meta: { changes: 1 } }) };
          }
        };
      }
    }
  };
  const response = await handleComfyuiQueueRequest(new Request(
    "https://worker.test/internal/comfyui/character/requeue",
    {
      method: "POST",
      headers: { authorization: "Bearer worker-secret", "content-type": "application/json" },
      body: JSON.stringify({
        project_id: "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6",
        job_id: "ccu_aba3527418003dadac38e8d7fdb0a8006e75b8d7"
      })
    }
  ), env);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), {
    ok: true, status: "queued", job_id: "ccu_aba3527418003dadac38e8d7fdb0a8006e75b8d7"
  });
  assert.match(statements[0].sql, /status='queued'/);
  assert.match(statements[0].sql, /attempts=MAX\(0, attempts-1\)/);
  assert.match(statements[0].sql, /status='claimed'/);
  assert.equal(statements[0].values[1], "ccu_aba3527418003dadac38e8d7fdb0a8006e75b8d7");
  assert.equal(statements[0].values[2], "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6");
});


test("character status includes the persisted visual QC report without exposing claim credentials", async () => {
  const qcReport = {
    character_id: "lead",
    status: "fail",
    confidence: 0.62,
    checks: { identity_match: "pass", joint_alignment: "fail" },
    defects: ["left elbow does not align"],
    correction_instructions: [{ part: "left_lower_arm", instruction: "align elbow joint to upper arm" }]
  };
  const project = {
    production: {
      character_asset_generation: { status: "manual_review", character_id: "lead", visual_qc_report: qcReport },
      character_assets: { lead: { visual_qc_report: qcReport } }
    }
  };
  const env = {
    COMFYUI_WORKER_TOKEN: "worker-secret",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            if (/FROM comfyui_character_jobs/.test(sql)) return {
              first: async () => ({ job_id: "ccu_" + "a".repeat(40), status: "failed", error: "manual review", result_json: null, updated_at: "2026-12-09T14:34:20.831Z" })
            };
            if (/FROM projects/.test(sql)) return {
              first: async () => ({ project_json: JSON.stringify(project) })
            };
            throw new Error("unexpected query: " + sql);
          }
        };
      }
    }
  };
  const response = await handleComfyuiQueueRequest(new Request(
    "https://worker.test/internal/comfyui/character/status?project_id=20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6",
    { headers: { authorization: "Bearer worker-secret" } }
  ), env);
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.deepEqual(body.qc_report, qcReport);
  assert.equal(body.character_id, "lead");
  assert.equal("claim_token" in body, false);
});
