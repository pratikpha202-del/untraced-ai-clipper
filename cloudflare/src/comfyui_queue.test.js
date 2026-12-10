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


test("QC-only character enqueue accepts only a complete existing non-ready rig and records no generation request", async () => {
  const statements = [];
  const secret = "test-google-oauth-secret";
  const digest = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode("UNTRACED_RENDER_UPLOAD_V2:" + secret)
  );
  const renderToken = [...new Uint8Array(digest)].map((value) => value.toString(16).padStart(2, "0")).join("");
  const parts = [
    "head", "torso", "left_upper_arm", "left_lower_arm", "left_hand",
    "right_upper_arm", "right_lower_arm", "right_hand",
    "left_upper_leg", "left_lower_leg", "left_foot",
    "right_upper_leg", "right_lower_leg", "right_foot", "eyes", "mouth"
  ];
  const checkpoint = (name) => ({ drive_file_id: "drive_file_" + name, sha256: "a".repeat(64) });
  const project = {
    project_id: "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6",
    owner_user_id: "123456", script: { status: "approved" },
    images: { qc: { status: "passed" } },
    production: {
      scenes: [{ scene: 1, drive_file_id: "drive_scene_123456", qc: { status: "passed" } }],
      character_bible: { characters: [{ id: "CHAR_01", identity_lock: true }] },
      character_assets: {
        CHAR_01: {
          status: "manual_review", reference: checkpoint("reference"),
          manifest: checkpoint("manifest"),
          rig_parts: Object.fromEntries(parts.map((part) => [part, checkpoint(part)]))
        }
      }
    }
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
              first: async () => ({ job_id: "ccu_" + "b".repeat(40), status: "queued", error: null })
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
      body: JSON.stringify({
        project_id: project.project_id,
        payload: { project, qc_only: true, character_id: "CHAR_01" }
      })
    }
  ), env);
  assert.equal(response.status, 200);
  assert.equal(statements[0].values.length, 6);
  assert.match(statements[0].sql, /comfyui_character_jobs\.status IN/);
  assert.match(statements[0].sql, /'failed','completed'/);
  const queuedPayload = JSON.parse(statements[0].values[3]);
  assert.equal(queuedPayload.qc_only, true);
  assert.equal(queuedPayload.character_id, "CHAR_01");
});


test("character claim hydrates the latest D1 project so partial Drive checkpoints resume", async () => {
  const projectId = "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6";
  const checkpoint = { drive_file_id: "drive_saved_head_123456", sha256: "a".repeat(64) };
  const latestProject = {
    project_id: projectId, owner_user_id: "123456",
    script: { status: "approved" }, images: { qc: { status: "passed" } },
    production: {
      scenes: [{ scene: 1, drive_file_id: "drive_scene_123456", qc: { status: "passed" } }],
      character_bible: { characters: [{ id: "lead", identity_lock: true }] },
      character_assets: { lead: { status: "in_progress", reference: checkpoint, rig_parts: { head: checkpoint } } }
    }
  };
  const staleProject = {
    project_id: projectId, owner_user_id: "123456",
    script: { status: "approved" }, production: { character_assets: {} }
  };
  const job = {
    job_id: "ccu_" + "a".repeat(40), project_id: projectId, user_id: "123456",
    payload_json: JSON.stringify({ project: staleProject, qc_only: false }), attempts: 2
  };
  const statements = [];
  const env = {
    COMFYUI_WORKER_TOKEN: "worker-secret",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            statements.push({ sql, values });
            return {
              run: async () => ({ meta: { changes: 1 } }),
              first: async () => {
                if (sql.includes("RETURNING job_id, project_id, user_id, payload_json, attempts")) return job;
                if (sql.includes("SELECT user_id, project_json FROM projects")) {
                  return { user_id: "123456", project_json: JSON.stringify(latestProject) };
                }
                return null;
              }
            };
          }
        };
      }
    }
  };
  const response = await handleComfyuiQueueRequest(new Request(
    "https://worker.test/internal/comfyui/character/claim?project_id=" + projectId,
    { headers: { authorization: "Bearer worker-secret" } }
  ), env);
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.job.payload.project.production.character_assets.lead.reference.drive_file_id, "drive_saved_head_123456");
  assert.equal(body.job.payload.project.production.character_assets.lead.rig_parts.head.sha256, "a".repeat(64));
  assert.equal(body.job.payload.qc_only, false);
  assert.ok(statements.some(({ sql }) => sql.includes("SELECT user_id, project_json FROM projects")));
});

test("character claim fails closed when the latest project owner does not match the queued job", async () => {
  const projectId = "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6";
  const statements = [];
  const env = {
    COMFYUI_WORKER_TOKEN: "worker-secret",
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            statements.push({ sql, values });
            return {
              run: async () => ({ meta: { changes: 1 } }),
              first: async () => {
                if (sql.includes("RETURNING job_id, project_id, user_id, payload_json, attempts")) {
                  return {
                    job_id: "ccu_" + "b".repeat(40), project_id: projectId, user_id: "123456",
                    payload_json: JSON.stringify({ project: {} }), attempts: 1
                  };
                }
                if (sql.includes("SELECT user_id, project_json FROM projects")) {
                  return { user_id: "999999", project_json: JSON.stringify({ project_id: projectId, owner_user_id: "999999" }) };
                }
                return null;
              }
            };
          }
        };
      }
    }
  };
  const response = await handleComfyuiQueueRequest(new Request(
    "https://worker.test/internal/comfyui/character/claim?project_id=" + projectId,
    { headers: { authorization: "Bearer worker-secret" } }
  ), env);
  assert.equal(response.status, 403);
  assert.equal((await response.json()).error, "character_job_project_owner_mismatch");
  assert.ok(statements.some(({ sql }) => sql.includes("SET status='failed'")));
});
