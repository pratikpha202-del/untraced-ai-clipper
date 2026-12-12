/**
 * Build leaf-level JSON mutations between a loaded project snapshot and the
 * current in-memory project. Arrays are atomic values; plain objects are
 * diffed recursively so independent departments can update separate fields.
 */
export function buildProjectJsonMutations(before, after) {
  const mutations = [];
  const isRecord = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
  const pathFor = (parent, key) => parent + '."' + String(key).replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"';
  const visit = (left, right, path) => {
    if (JSON.stringify(left) === JSON.stringify(right)) return;
    if (isRecord(left) && isRecord(right)) {
      const keys = new Set([...Object.keys(left), ...Object.keys(right)]);
      for (const key of keys) {
        const childPath = pathFor(path, key);
        if (!Object.prototype.hasOwnProperty.call(right, key)) {
          mutations.push({ op: "remove", path: childPath });
        } else if (!Object.prototype.hasOwnProperty.call(left, key)) {
          mutations.push({ op: "set", path: childPath, value: right[key] });
        } else {
          visit(left[key], right[key], childPath);
        }
      }
      return;
    }
    mutations.push({ op: "set", path, value: right });
  };
  visit(before, after, "$");
  return mutations;
}

export function buildProjectJsonUpdateExpression(mutations) {
  let expression = "project_json";
  const bindings = [];
  for (const mutation of mutations || []) {
    if (mutation.op === "remove") {
      expression = `json_remove(${expression}, ?)`;
      bindings.push(mutation.path);
    } else if (mutation.op === "set") {
      expression = `json_set(${expression}, ?, json(?))`;
      bindings.push(mutation.path, JSON.stringify(mutation.value));
    } else {
      throw new Error("Unknown project JSON mutation: " + mutation.op);
    }
  }
  return { expression, bindings };
}
