const VALID_DEPARTMENTS = new Set([
  "character", "character_references", "scene", "voice", "audio",
  "flow", "image", "image_qc", "animation", "compositing", "render_qc", "render", "editor", "qa"
]);

function required(value, label) {
  const text = String(value ?? "").trim();
  if (!text) throw new Error(label + " is required.");
  return text;
}

export function normalizeDepartmentCheckpoint(input) {
  const projectId = required(input?.projectId, "projectId");
  const scriptVersion = required(input?.scriptVersion, "scriptVersion");
  const department = required(input?.department, "department").toLowerCase();
  const taskKey = required(input?.taskKey, "taskKey");
  if (!VALID_DEPARTMENTS.has(department)) throw new Error("Unknown production department: " + department);
  const status = required(input?.status || "pending", "status").toLowerCase();
  const payload = input?.payload ?? {};
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Error("Department checkpoint payload must be a JSON object.");
  }
  return { projectId, scriptVersion, department, taskKey, status, payload,
    attempt: Math.max(0, Math.floor(Number(input?.attempt) || 0)) };
}

/**
 * Persist only one department/task row. Concurrent departments never replace
 * the aggregate project_json or each other's checkpoint data.
 */
export async function saveDepartmentCheckpoint(db, input) {
  if (!db?.prepare) throw new Error("A D1 database binding is required.");
  const item = normalizeDepartmentCheckpoint(input);
  const updatedAt = new Date().toISOString();
  await db.prepare(`INSERT INTO production_department_checkpoints
    (project_id, script_version, department, task_key, status, checkpoint_json, attempt, updated_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(project_id, script_version, department, task_key) DO UPDATE SET
      status = excluded.status,
      checkpoint_json = excluded.checkpoint_json,
      attempt = MAX(production_department_checkpoints.attempt, excluded.attempt),
      updated_at = excluded.updated_at`)
    .bind(item.projectId, item.scriptVersion, item.department, item.taskKey,
      item.status, JSON.stringify(item.payload), item.attempt, updatedAt).run();
  return { ...item, updatedAt };
}

/** Read a department's exact script-version checkpoint; stale script outputs never match. */
export async function getDepartmentCheckpoint(db, input) {
  if (!db?.prepare) throw new Error("A D1 database binding is required.");
  const item = normalizeDepartmentCheckpoint({ ...input, status: input?.status || "pending", payload: {} });
  const row = await db.prepare(`SELECT status, checkpoint_json, attempt, updated_at
    FROM production_department_checkpoints
    WHERE project_id = ? AND script_version = ? AND department = ? AND task_key = ?`)
    .bind(item.projectId, item.scriptVersion, item.department, item.taskKey).first();
  if (!row) return null;
  let payload;
  try { payload = JSON.parse(row.checkpoint_json || "{}"); }
  catch { throw new Error("Saved department checkpoint JSON is invalid."); }
  return { ...item, status: row.status, payload, attempt: Number(row.attempt || 0), updatedAt: row.updated_at };
}


/** Stable SHA-256 version for approved script-bound checkpoints. */
export async function createScriptVersion(script) {
  const source = String(script ?? "");
  if (!source.trim()) throw new Error("Approved script is required to derive a checkpoint version.");
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(source));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** List one department's checkpoints for the exact approved-script version. */
export async function listDepartmentCheckpoints(db, input) {
  if (!db?.prepare) throw new Error("A D1 database binding is required.");
  const projectId = required(input?.projectId, "projectId");
  const scriptVersion = required(input?.scriptVersion, "scriptVersion");
  const department = required(input?.department, "department").toLowerCase();
  if (!VALID_DEPARTMENTS.has(department)) throw new Error("Unknown production department: " + department);
  const result = await db.prepare(`SELECT task_key, status, checkpoint_json, attempt, updated_at
    FROM production_department_checkpoints
    WHERE project_id = ? AND script_version = ? AND department = ?
    ORDER BY task_key ASC`)
    .bind(projectId, scriptVersion, department).all();
  return (result?.results || []).map((row) => {
    let payload;
    try { payload = JSON.parse(row.checkpoint_json || "{}"); }
    catch { throw new Error("Saved department checkpoint JSON is invalid for " + row.task_key + "."); }
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      throw new Error("Saved department checkpoint payload is invalid for " + row.task_key + ".");
    }
    return {
      projectId, scriptVersion, department, taskKey: row.task_key,
      status: row.status, payload, attempt: Number(row.attempt || 0), updatedAt: row.updated_at
    };
  });
}
