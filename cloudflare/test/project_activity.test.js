import test from "node:test";
import assert from "node:assert/strict";
import { isCurrentProjectForOwner } from "../src/project_activity.js";

function dbWith(row) {
  let sqlSeen = "";
  return {
    get sql() { return sqlSeen; },
    prepare(sql) {
      sqlSeen = sql;
      return { bind(projectId) {
        assert.equal(projectId, "project_old_123456789");
        return { first: async () => row };
      } };
    }
  };
}

test("selected project remains eligible for workflow notifications", async () => {
  const db = dbWith({ project_id: "project_old_123456789", active_project_id: "project_old_123456789" });
  assert.equal(await isCurrentProjectForOwner(db, "project_old_123456789"), true);
  assert.match(db.sql, /user_latest_projects/);
});

test("delayed workflow for a project superseded by a newer selection is suppressed", async () => {
  const db = dbWith({ project_id: "project_old_123456789", active_project_id: "project_new_123456789" });
  assert.equal(await isCurrentProjectForOwner(db, "project_old_123456789"), false);
});

test("missing project record fails closed", async () => {
  assert.equal(await isCurrentProjectForOwner(dbWith(null), "project_old_123456789"), false);
});

test("missing active-project pointer fails closed", async () => {
  assert.equal(await isCurrentProjectForOwner(
    dbWith({ project_id: "project_old_123456789", active_project_id: null }),
    "project_old_123456789"
  ), false);
});
