/**
 * Build leaf-level JSON mutations between a loaded project snapshot and the
 * current in-memory project. Objects and array elements are diffed recursively;
 * append-only scene arrays use JSON1's atomic append path to preserve parallel work.
 */
export function buildProjectJsonMutations(before, after) {
  const mutations = [];
  const isRecord = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
  const pathFor = (parent, key) => parent + '."' + String(key).replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"';
  const indexPath = (parent, index) => parent + "[" + index + "]";
  const visit = (left, right, path) => {
    if (JSON.stringify(left) === JSON.stringify(right)) return;
    if (isRecord(left) && isRecord(right)) {
      const keys = new Set([...Object.keys(left), ...Object.keys(right)]);
      for (const key of keys) {
        const childPath = pathFor(path, key);
        if (!Object.prototype.hasOwnProperty.call(right, key)) mutations.push({ op: "remove", path: childPath });
        else if (!Object.prototype.hasOwnProperty.call(left, key)) mutations.push({ op: "set", path: childPath, value: right[key] });
        else visit(left[key], right[key], childPath);
      }
      return;
    }
    if (Array.isArray(left) && Array.isArray(right)) {
      const sharedLength = Math.min(left.length, right.length);
      for (let index = 0; index < sharedLength; index += 1) visit(left[index], right[index], indexPath(path, index));
      for (let index = sharedLength; index < right.length; index += 1) mutations.push({ op: "append", path: path + "[#]", value: right[index] });
      for (let index = left.length - 1; index >= right.length; index -= 1) mutations.push({ op: "remove", path: indexPath(path, index) });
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
    } else if (mutation.op === "append") {
      expression = `json_insert(${expression}, ?, json(?))`;
      bindings.push(mutation.path, JSON.stringify(mutation.value));
    } else {
      throw new Error("Unknown project JSON mutation: " + mutation.op);
    }
  }
  return { expression, bindings };
}
