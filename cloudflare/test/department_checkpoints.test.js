import test from "node:test";
import assert from "node:assert/strict";
import { normalizeDepartmentCheckpoint, createScriptVersion, listDepartmentCheckpoints, saveDepartmentCheckpoint } from "../src/department_checkpoints.js";

test("normalizes independent department checkpoint identity and payload", () => {
  assert.deepEqual(normalizeDepartmentCheckpoint({
    projectId: "project-123", scriptVersion: "script-v2", department: "Scene",
    taskKey: "scene-004", status: "ready", payload: { prompt: "A courtyard" }, attempt: 2
  }), {
    projectId: "project-123", scriptVersion: "script-v2", department: "scene",
    taskKey: "scene-004", status: "ready", payload: { prompt: "A courtyard" }, attempt: 2
  });
});

test("rejects missing identities, unknown departments and non-object payloads", () => {
  assert.throws(() => normalizeDepartmentCheckpoint({}), /projectId is required/);
  assert.throws(() => normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v1", department: "unknown", taskKey: "t"
  }), /Unknown production department/);
  assert.throws(() => normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v1", department: "scene", taskKey: "t", payload: []
  }), /payload must be a JSON object/);
});

test("registers separate Animation, Compositing and final render QC departments", () => {
  for (const department of ["animation", "compositing", "render_qc"]) {
    assert.equal(normalizeDepartmentCheckpoint({
      projectId: "project-123", scriptVersion: "script-v1",
      department, taskKey: "stage-9x16", status: "generating"
    }).department, department);
  }
});

test("script version is part of the checkpoint identity so old script outputs cannot be reused", () => {
  const oldVersion = normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v1", department: "scene", taskKey: "scene-1"
  });
  const newVersion = normalizeDepartmentCheckpoint({
    projectId: "p", scriptVersion: "v2", department: "scene", taskKey: "scene-1"
  });
  assert.notEqual(oldVersion.scriptVersion, newVersion.scriptVersion);
  assert.equal(oldVersion.taskKey, newVersion.taskKey);
});


test("script version is a stable SHA-256 digest and changes with approved script content", async () => {
  const first = await createScriptVersion("Approved story v1");
  const same = await createScriptVersion("Approved story v1");
  const changed = await createScriptVersion("Approved story v2");
  assert.equal(first, same);
  assert.notEqual(first, changed);
  assert.match(first, /^[a-f0-9]{64}$/);
});

test("lists only exact project, script-version and department checkpoints", async () => {
  let bound;
  const db = {
    prepare(sql) {
      assert.match(sql, /WHERE project_id = \? AND script_version = \? AND department = \?/);
      return {
        bind(...values) {
          bound = values;
          return {
            async all() {
              return { results: [
                { task_key: "scene-001", status: "ready", checkpoint_json: JSON.stringify({ scene: 1, image_prompt: "A courtyard" }), attempt: 1, updated_at: "2026-12-12T00:00:00.000Z" },
                { task_key: "scene-002", status: "ready", checkpoint_json: JSON.stringify({ scene: 2, image_prompt: "A library" }), attempt: 2, updated_at: "2026-12-12T00:01:00.000Z" }
              ] };
            }
          };
        }
      };
    }
  };
  const items = await listDepartmentCheckpoints(db, { projectId: "p-1", scriptVersion: "v1", department: "Scene" });
  assert.deepEqual(bound, ["p-1", "v1", "scene"]);
  assert.equal(items.length, 2);
  assert.equal(items[0].payload.scene, 1);
  assert.equal(items[1].payload.image_prompt, "A library");
});

test("rejects malformed saved department checkpoint payloads", async () => {
  const db = {
    prepare() {
      return { bind() { return { async all() {
        return { results: [{ task_key: "scene-001", status: "ready", checkpoint_json: "[]", attempt: 0 }] };
      } }; } };
    }
  };
  await assert.rejects(
    listDepartmentCheckpoints(db, { projectId: "p-1", scriptVersion: "v1", department: "scene" }),
    /payload is invalid/
  );
});


test("image, Flow and QC checkpoint departments are accepted", () => {
  for (const department of ["image", "flow", "image_qc"]) {
    assert.equal(normalizeDepartmentCheckpoint({
      projectId: "p", scriptVersion: "v1", department, taskKey: "task-1"
    }).department, department);
  }
});

test("concurrent department writes use isolated upsert keys and never replace project_json", async () => {
  const writes = [];
  const db = {
    prepare(sql) {
      assert.match(sql, /INSERT INTO production_department_checkpoints/);
      assert.match(sql, /ON CONFLICT\(project_id, script_version, department, task_key\)/);
      assert.doesNotMatch(sql, /UPDATE projects|project_json/i);
      return {
        bind(...values) {
          return { async run() { writes.push(values); return { success: true }; } };
        }
      };
    }
  };
  await Promise.all([
    saveDepartmentCheckpoint(db, {
      projectId: "p", scriptVersion: "v1", department: "flow", taskKey: "manifest",
      status: "ready", payload: { manifest: "flow.json" }
    }),
    saveDepartmentCheckpoint(db, {
      projectId: "p", scriptVersion: "v1", department: "image", taskKey: "scene-0001",
      status: "ready", payload: { scene: 1, drive_file_id: "drive-1" }
    }),
    saveDepartmentCheckpoint(db, {
      projectId: "p", scriptVersion: "v1", department: "image_qc", taskKey: "qc",
      status: "ready", payload: { approved: 1 }
    })
  ]);
  assert.equal(writes.length, 3);
  assert.deepEqual(writes.map((row) => row.slice(0, 4)), [
    ["p", "v1", "flow", "manifest"],
    ["p", "v1", "image", "scene-0001"],
    ["p", "v1", "image_qc", "qc"]
  ]);
});
