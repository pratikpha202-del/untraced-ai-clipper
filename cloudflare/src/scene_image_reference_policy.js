export function resolveSceneImageReferencePolicy({ backgroundOnly = false, characterCount = 0 } = {}) {
  const count = Number(characterCount);
  if (!Number.isInteger(count) || count < 0) {
    throw new TypeError("characterCount must be a non-negative integer");
  }
  if (backgroundOnly) {
    return { backgroundOnly: true, reason: "configured_background_only", useCharacterReferences: false };
  }
  if (count > 4) {
    return { backgroundOnly: true, reason: "large_cast_background_plate", useCharacterReferences: false };
  }
  return { backgroundOnly: false, reason: "reference_guided", useCharacterReferences: count > 0 };
}
