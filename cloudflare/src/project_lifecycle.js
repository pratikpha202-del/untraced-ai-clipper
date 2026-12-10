export const TERMINAL_PROJECT_STATUSES = new Set([
  "video_approved", "awaiting_metadata_approval", "metadata_approved",
  "published", "completed", "cancelled", "cleanup_cancelled"
]);

export function isProjectTerminal(status) {
  return TERMINAL_PROJECT_STATUSES.has(String(status || ""));
}

export function describeActiveProject(project) {
  if (!project || isProjectTerminal(project.status)) return null;
  const topic = String(project.topic || project.project_id || "Untitled story");
  const status = String(project.status || "unknown");
  return {
    project_id: String(project.project_id || ""),
    topic,
    status,
    message: [
      "⏳ Ek story ajun active aahe; navin story ata start karu shakat nahi.",
      "Current: " + topic,
      "Status: " + status,
      "Project: " + String(project.project_id || "unknown"),
      "",
      "Aadhi ya project cha video complete/approve kar, kiwa /cancelproject pathavun ha project cancel kar.",
      "Existing script, audio ani saved assets cancel kelyavar delete honar nahit; fakt pudhcha production thambel."
    ].join("\n")
  };
}

export function buildSeriesPartRecord({ seriesId, partNumber, totalParts, topic, language, duration }) {
  const part = Number(partNumber);
  const total = Number(totalParts);
  if (!String(seriesId || "").trim() || !Number.isInteger(part) || !Number.isInteger(total) || total < 2 || part < 1 || part > total) {
    throw new Error("A valid series ID and part number within the total are required.");
  }
  return {
    series_id: String(seriesId),
    part_number: part,
    total_parts: total,
    topic: String(topic || "").trim(),
    language: String(language || "Hindi"),
    target_duration: String(duration || "5-7"),
    status: "queued",
    script_status: "not_started",
    audio_status: "not_started",
    video_status: "not_started",
    continuity_from_previous: part > 1,
    continuity_to_next: part < total
  };
}

export function canStartNextSeriesPart(series, currentPart) {
  const part = Number(currentPart);
  const total = Number(series?.total_parts);
  const completed = series?.parts?.find((item) => Number(item.part_number) === part);
  return Boolean(series?.enabled && Number.isInteger(part) && part >= 1 && part < total &&
    completed?.status === "complete" && completed?.script_status === "approved" &&
    completed?.audio_status === "ready" && completed?.video_status === "approved");
}
