/** Persist only the Browser Run session identifier; never export browser cookies or auth tokens. */
export async function getOrCreateFlowBrowserSession(env, userId) {
  const owner = String(userId || "").trim();
  if (!owner) throw new Error("A Telegram user ID is required for a private Flow session.");
  if (!env?.DB || !env?.BROWSER) throw new Error("D1 and Browser Run bindings are required.");
  const saved = await env.DB.prepare("SELECT session_id FROM flow_browser_sessions WHERE user_id = ?").bind(owner).first();
  if (saved?.session_id) {
    try {
      const active = await env.BROWSER.getSession(saved.session_id);
      if (active) return { sessionId: saved.session_id, reused: true };
    } catch (error) {
      const detail = String(error?.message || error);
      if (/429|rate.?limit|too many requests/i.test(detail)) throw error;
      console.warn("Saved Google Flow browser session is no longer available", detail.slice(0, 160));
    }
    await env.DB.prepare("DELETE FROM flow_browser_sessions WHERE user_id = ? AND session_id = ?").bind(owner, saved.session_id).run();
  }
  try {
    const limits = await env.BROWSER.limits();
    console.log("Google Flow Browser Run limits snapshot", JSON.stringify(limits).slice(0, 700));
  } catch (error) {
    console.warn("Google Flow Browser Run limits check unavailable", String(error?.message || error).slice(0, 160));
  }
  const created = await env.BROWSER.acquire({ keepAlive: 20 * 60 * 1000, targets: true });
  if (!created?.sessionId) throw new Error("Browser Run did not return a session ID.");
  try {
    await env.DB.prepare("INSERT INTO flow_browser_sessions (user_id, session_id, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET session_id = excluded.session_id, updated_at = excluded.updated_at")
      .bind(owner, created.sessionId, new Date().toISOString()).run();
  } catch (error) {
    try { await env.BROWSER.closeSession(created.sessionId); } catch {}
    throw error;
  }
  return { sessionId: created.sessionId, reused: false };
}
