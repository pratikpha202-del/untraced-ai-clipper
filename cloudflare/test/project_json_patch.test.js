import test from "node:test";
import assert from "node:assert/strict";
import { buildProjectJsonMutations, buildProjectJsonUpdateExpression } from "../src/project_json_patch.js";

test("project JSON diff isolates independent department fields", () => {
  const before = {
    status: "production_pack_generating",
    production: { character_bible: { characters: [] }, scenes: [{ scene: 1, image_prompt: "old" }] },
    voice: null
  };
  const after = structuredClone(before);
  after.production.character_bible.characters.push({ id: "hero" });
  after.voice = { status: "ready", file_id: "voice-file" };
  const mutations = buildProjectJsonMutations(before, after);
  assert.deepEqual(mutations, [
    { op: "append", path: '$."production"."character_bible"."characters"[#]', value: { id: "hero" } },
    { op: "set", path: '$."voice"', value: { status: "ready", file_id: "voice-file" } }
  ]);
});

test("project JSON diff supports deletes, null values, arrays and escaped keys", () => {
  const mutations = buildProjectJsonMutations(
    { keep: 1, removeMe: true, nested: { old: "x" }, list: [1], "odd.key": 1 },
    { keep: 1, nested: { old: null }, list: [2, 3], "odd.key": 2 }
  );
  assert.deepEqual(mutations, [
    { op: "remove", path: '$."removeMe"' },
    { op: "set", path: '$."nested"."old"', value: null },
    { op: "set", path: '$."list"[0]', value: 2 },
    { op: "append", path: '$."list"[#]', value: 3 },
    { op: "set", path: '$."odd.key"', value: 2 }
  ]);
});


test("project JSON diff patches one scene record without replacing sibling scenes", () => {
  const mutations = buildProjectJsonMutations(
    { production: { scenes: [
      { scene: 1, image_prompt: "first", drive_file_id: null },
      { scene: 2, image_prompt: "second", drive_file_id: null }
    ] } },
    { production: { scenes: [
      { scene: 1, image_prompt: "first", drive_file_id: "drive-scene-1" },
      { scene: 2, image_prompt: "second", drive_file_id: null }
    ] } }
  );
  assert.deepEqual(mutations, [
    { op: "set", path: '$."production"."scenes"[0]."drive_file_id"', value: "drive-scene-1" }
  ]);
});

test("SQLite update expression applies only supplied JSON paths atomically", () => {
  const built = buildProjectJsonUpdateExpression([
    { op: "set", path: '$."voice"', value: { status: "ready" } },
    { op: "append", path: '$."production"."scenes"[#]', value: { scene: 2 } },
    { op: "remove", path: '$."temporary"' }
  ]);
  assert.equal(built.expression, 'json_remove(json_insert(json_set(project_json, ?, json(?)), ?, json(?)), ?)');
  assert.deepEqual(built.bindings, [
    '$."voice"', '{"status":"ready"}', '$."production"."scenes"[#]', '{"scene":2}', '$."temporary"'
  ]);
});

test("large project checkpoint mutations are split under the D1 binding budget", async () => {
  const { chunkProjectJsonMutations } = await import("../src/project_json_patch.js");
  const mutations = Array.from({ length: 145 }, (_, index) => ({
    op: index % 3 === 0 ? "remove" : "set",
    path: '$."production"."scenes"[' + index + ']."checkpoint"',
    ...(index % 3 === 0 ? {} : { value: { scene: index + 1 } })
  }));
  const chunks = chunkProjectJsonMutations(mutations, 80);
  assert.ok(chunks.length > 1);
  assert.deepEqual(chunks.flat(), mutations);
  for (const chunk of chunks) {
    const built = buildProjectJsonUpdateExpression(chunk);
    assert.ok(built.bindings.length <= 80);
    assert.ok(built.bindings.length + 5 <= 100);
  }
});

test("empty project checkpoint mutation list yields no JSON patch chunks", async () => {
  const { chunkProjectJsonMutations } = await import("../src/project_json_patch.js");
  assert.deepEqual(chunkProjectJsonMutations([]), []);
});
