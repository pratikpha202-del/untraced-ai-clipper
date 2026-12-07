// Generate Cloudflare Durable Workflow IDs within a conservative length bound.
// A fresh nonce prevents reusing a previously-created instance ID. Project-level
// locking, not the instance ID, prevents concurrent production for one project.
export function createProductionResumeWorkflowId(kind, projectId, nonce = crypto.randomUUID()) {
  const projectToken = String(projectId || "").replace(/[^A-Za-z0-9_-]/g, "").slice(-24);
  const kindToken = String(kind || "resume").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 12) || "resume";
  const nonceToken = String(nonce || "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 16);
  if (!projectToken || !nonceToken) throw new Error("Resume workflow ID requires a project ID and unique nonce.");
  const id = "resume-" + kindToken + "-" + projectToken + "-" + nonceToken;
  if (id.length > 80) throw new Error("Generated resume workflow ID exceeds the safe length limit.");
  return id;
}
