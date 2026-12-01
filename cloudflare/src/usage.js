export async function recordUsage(env, record) {
  try {
    await env.DB.prepare("INSERT INTO usage_events (request_id,user_id,project_id,model,usage_type,status,prompt_tokens,output_tokens,total_tokens,error_code,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)")
      .bind(record.request_id, String(record.user_id), record.project_id || null, record.model || null,
        record.usage_type || "script_generation", record.status, record.prompt_tokens || 0,
        record.output_tokens || 0, record.total_tokens || 0, record.error_code || null,
        record.created_at || new Date().toISOString()).run();
  } catch (error) { console.error("Usage tracking write failed", error); }
}
export async function usageSummary(env) {
  const today = new Date().toISOString().slice(0, 10);
  const month = today.slice(0, 7);
  const [daily, monthly, lifetime, users] = await Promise.all([
    env.DB.prepare("SELECT COUNT(*) AS calls,COALESCE(SUM(prompt_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE substr(created_at,1,10)=? AND status='success'").bind(today).first(),
    env.DB.prepare("SELECT COUNT(*) AS calls,COALESCE(SUM(prompt_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE substr(created_at,1,7)=? AND status='success'").bind(month).first(),
    env.DB.prepare("SELECT COUNT(*) AS calls,COALESCE(SUM(prompt_tokens),0) AS input_tokens,COALESCE(SUM(output_tokens),0) AS output_tokens,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE status='success'").first(),
    env.DB.prepare("SELECT user_id,COUNT(*) AS calls,COALESCE(SUM(total_tokens),0) AS total_tokens FROM usage_events WHERE status='success' GROUP BY user_id ORDER BY total_tokens DESC LIMIT 20").all()
  ]);
  const fmt = (r) => "Calls: " + (r?.calls || 0) + " | Input: " + (r?.input_tokens || 0) + " | Output: " + (r?.output_tokens || 0) + " | Total: " + (r?.total_tokens || 0) + " tokens";
  const userLines = (users?.results || []).map((r) => "• " + r.user_id + ": " + r.calls + " calls, " + r.total_tokens + " tokens").join("\n") || "No usage recorded yet.";
  return "UNTRACED PRIVATE USAGE\n\nToday (" + today + ")\n" + fmt(daily) + "\n\nThis month (" + month + ")\n" + fmt(monthly) + "\n\nAll time\n" + fmt(lifetime) + "\n\nUser breakdown\n" + userLines + "\n\nNote: Recorded token counts only; not Google's live remaining quota or a bill estimate.";
}
