const CONTACT = "Pratikpha202@gmail.com";
const UPDATED = "December 3, 2026";

const pages = {
  "/privacy-policy": {
    title: "Privacy Policy",
    body: `
      <p>This Privacy Policy explains how UNTRACED AI STUDIO ("UNTRACED", "we", "us") handles information when you use our Telegram-connected content creation and social publishing tools.</p>
      <h2>Information we handle</h2>
      <ul>
        <li><strong>Telegram information:</strong> Telegram user/chat identifiers, username and first name when supplied, and messages or commands you send to the bot.</li>
        <li><strong>Project information:</strong> topics, prompts, scripts, generated production metadata, workflow status, and references needed to continue your projects.</li>
        <li><strong>Connected account information:</strong> authorization tokens and identifiers for services you choose to connect, including YouTube, Google Drive, Facebook Pages and Instagram Professional accounts. OAuth credentials are stored encrypted by the service.</li>
        <li><strong>Technical information:</strong> operational logs and error details needed to secure, troubleshoot and maintain the service.</li>
      </ul>
      <h2>How we use information</h2>
      <p>We use this information to operate the bot, create and manage requested content, resume workflows, connect accounts, carry out publishing actions you authorize, provide support, prevent abuse and maintain service security.</p>
      <h2>Service providers and sharing</h2>
      <p>UNTRACED uses infrastructure and APIs from Cloudflare (hosting and database), Telegram (bot messaging and file delivery), Google (including AI and Google/YouTube services), Groq (AI fallback when configured), Meta (Facebook and Instagram account authorization and related APIs), and GitHub Actions for deployment and certain workflow automation. Information needed for a requested feature may be processed by the relevant provider under that provider's terms and privacy policy. We do not sell personal information.</p>
      <h2>Storage and security</h2>
      <p>Project records and connection metadata are stored in the service database. OAuth credentials are encrypted before storage. We use access controls and security measures intended to protect information, but no internet service can guarantee absolute security. Telegram and other connected providers may separately retain information under their own policies.</p>
      <h2>Retention</h2>
      <p>We retain information for as long as needed to provide the service, maintain project continuity, meet security and legal requirements, and resolve disputes. You may request deletion using the contact below. Some information may remain temporarily in backups, provider systems or records we must retain for legitimate legal or security reasons.</p>
      <h2>Your choices and rights</h2>
      <p>You can stop using the bot, disconnect connected accounts through the relevant provider settings, and request access, correction or deletion of information held by UNTRACED. Disconnecting a provider may not automatically delete information already held by that provider.</p>
      <h2>Children</h2>
      <p>The service is not intended for children under 13. If you believe a child has provided personal information, contact us so we can review the request.</p>
      <h2>Changes</h2>
      <p>We may update this policy when the service changes. The updated date shown above indicates the latest revision.</p>
      <h2>Contact</h2>
      <p>Privacy questions and requests: <a href="mailto:${CONTACT}">${CONTACT}</a>.</p>`
  },
  "/terms": {
    title: "Terms of Service",
    body: `
      <p>These Terms govern your use of UNTRACED AI STUDIO ("UNTRACED", "we", "us"), including its Telegram bot, content-generation workflows and optional social account connections. By using the service, you agree to these Terms.</p>
      <h2>Eligibility and account security</h2>
      <p>You must be legally able to use the service and any connected platform. Keep your Telegram and connected accounts secure. You are responsible for activity performed through your account and for ensuring that account connections are authorized by you.</p>
      <h2>Acceptable use</h2>
      <p>Do not use UNTRACED to violate laws, platform rules, privacy or intellectual-property rights; distribute harmful or deceptive material; impersonate others; or interfere with the service or its security. You are responsible for reviewing generated content before using it.</p>
      <h2>AI-generated content</h2>
      <p>Generated scripts, images, audio, metadata and other outputs may be inaccurate, incomplete, similar to other outputs or unsuitable without review. You are responsible for checking facts, permissions, rights and suitability before publication.</p>
      <h2>Connected platforms and publishing</h2>
      <p>Connecting Facebook, Instagram, YouTube or Google authorizes the relevant integrations only within the permissions you grant. You remain responsible for complying with each platform's terms, policies and publishing requirements. Platform access, API behavior and availability may change independently of UNTRACED.</p>
      <h2>Ownership and permissions</h2>
      <p>You retain rights you already hold in material you submit. You must have all rights and permissions needed to submit, generate, store and publish that material. Subject to third-party rights and applicable law, you may use outputs for your intended purposes.</p>
      <h2>Availability and changes</h2>
      <p>We may modify, suspend or discontinue features to maintain security, comply with law or respond to provider changes. We do not guarantee uninterrupted or error-free operation, or any particular reach, engagement, monetization or publishing outcome.</p>
      <h2>Disclaimer and limitation</h2>
      <p>To the extent permitted by law, the service is provided "as is" and "as available". Nothing in these Terms excludes liability that cannot lawfully be excluded. To the extent permitted by law, UNTRACED is not liable for indirect or consequential losses arising from use of the service or third-party platform interruptions.</p>
      <h2>Termination</h2>
      <p>You may stop using the service and revoke third-party access at any time through the relevant platform settings. We may restrict access for misuse, security risks or legal reasons.</p>
      <h2>Changes and contact</h2>
      <p>We may update these Terms as the service evolves. Questions: <a href="mailto:${CONTACT}">${CONTACT}</a>.</p>`
  },
  "/data-deletion": {
    title: "User Data Deletion Instructions",
    body: `
      <p>You can request deletion of personal information associated with your use of UNTRACED AI STUDIO, including information linked to a Telegram account or connected Facebook/Instagram account.</p>
      <h2>How to request deletion</h2>
      <ol>
        <li>Email <a href="mailto:${CONTACT}?subject=UNTRACED%20Data%20Deletion%20Request">${CONTACT}</a> with the subject <strong>UNTRACED Data Deletion Request</strong>.</li>
        <li>In the message, identify the service account using your Telegram numeric user ID and, if relevant, the Facebook Page or Instagram username you connected. Do not send passwords, access tokens, app secrets or authentication codes.</li>
        <li>We may ask for reasonable information to verify that you control the account before processing the request.</li>
      </ol>
      <h2>What deletion covers</h2>
      <p>After verification, we will delete or de-identify personal information and project records that we control, including stored project data and connected-account token records, unless retention is required for legal, security or legitimate operational reasons.</p>
      <h2>Third-party services</h2>
      <p>This request applies to information controlled by UNTRACED. It does not automatically delete information held by Telegram, Meta, Google, YouTube, Cloudflare or other providers. You may also need to remove UNTRACED app access in the relevant provider's account settings and submit deletion requests directly to that provider.</p>
      <h2>Timing and confirmation</h2>
      <p>We will acknowledge your request and provide an update after verifying it. Processing time may depend on the scope of the request and applicable legal requirements. Some residual copies may remain temporarily in protected backups before being overwritten.</p>
      <p>Contact: <a href="mailto:${CONTACT}">${CONTACT}</a>.</p>`
  }
};

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

export function handleLegalPage(request) {
  const url = new URL(request.url);
  const page = pages[url.pathname.replace(/\/+$/, "") || "/"];
  if (!page) return null;
  if (request.method !== "GET" && request.method !== "HEAD") return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
  const nav = Object.entries(pages).map(([path, item]) => `<a href="${path}"${path === url.pathname ? ' aria-current="page"' : ""}>${escapeHtml(item.title)}</a>`).join("");
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="index,follow"><title>${escapeHtml(page.title)} — UNTRACED AI STUDIO</title><style>*{box-sizing:border-box}body{margin:0;background:#0b0d12;color:#e8eaf0;font:16px/1.7 system-ui,-apple-system,Segoe UI,sans-serif}.wrap{max-width:820px;margin:0 auto;padding:36px 22px 64px}.brand{font-size:13px;letter-spacing:.22em;color:#a9b3c5;font-weight:700}h1{font-size:clamp(30px,6vw,44px);line-height:1.15;margin:16px 0 8px}h2{font-size:20px;margin:30px 0 8px;color:#fff}p,li{color:#c9ced8}a{color:#9fc4ff}nav{display:flex;flex-wrap:wrap;gap:12px 20px;padding:18px 0 22px;border-bottom:1px solid #29303b;margin-bottom:26px}nav a{font-size:14px;text-decoration:none}footer{border-top:1px solid #29303b;margin-top:38px;padding-top:18px;color:#929bab;font-size:13px}.date{color:#929bab;font-size:13px}</style></head><body><main class="wrap"><div class="brand">UNTRACED AI STUDIO</div><h1>${escapeHtml(page.title)}</h1><div class="date">Last updated: ${UPDATED}</div><nav aria-label="Legal pages">${nav}</nav><article>${page.body}</article><footer>Contact: <a href="mailto:${CONTACT}">${CONTACT}</a></footer></main></body></html>`;
  return new Response(request.method === "HEAD" ? null : html, {
    status: 200,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "public, max-age=300",
      "x-content-type-options": "nosniff",
      "referrer-policy": "strict-origin-when-cross-origin"
    }
  });
}
