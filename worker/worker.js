// Cloudflare Worker: triggers one repository's scraper via workflow_dispatch on a cron, and
// alerts an operator Telegram chat when GitHub rejects the call (expired or revoked token)
// or when the token expires soon. Without these alerts a dead token silently stops the bot.
//
// Vars:    REPO (e.g. "Sofoca/scoutbot-m"), WORKFLOW (default "run-scraper.yml")
// Secrets: GITHUB_PAT, OPS_TELEGRAM_TOKEN, OPS_TELEGRAM_CHAT_ID (alerts are optional)
// KV:      ALERTS (optional) deduplicates alerts; without it every failing tick alerts.

const FAILURE_REPEAT_SECONDS = 6 * 3600;
const EXPIRY_WARN_DAYS = 14;

async function triggerWorkflow(env) {
  const workflow = env.WORKFLOW || "run-scraper.yml";
  const res = await fetch(
    `https://api.github.com/repos/${env.REPO}/actions/workflows/${workflow}/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `token ${env.GITHUB_PAT}`,
        Accept: "application/vnd.github.v3+json",
        "Content-Type": "application/json",
        "User-Agent": "scoutbot-trigger-worker",
      },
      body: JSON.stringify({ ref: "main" }),
    },
  );
  console.log(`Triggered ${env.REPO}/${workflow}: ${res.status}`);
  return res;
}

async function sendAlert(env, text) {
  if (!env.OPS_TELEGRAM_TOKEN || !env.OPS_TELEGRAM_CHAT_ID) return;
  await fetch(`https://api.telegram.org/bot${env.OPS_TELEGRAM_TOKEN}/sendMessage`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ chat_id: env.OPS_TELEGRAM_CHAT_ID, text: text.slice(0, 4000) }),
  });
}

// Send at most once per `ttl` for a key (needs the ALERTS KV binding).
async function alertOnce(env, key, ttl, text) {
  if (env.ALERTS) {
    if (await env.ALERTS.get(key)) return;
    await env.ALERTS.put(key, "1", { expirationTtl: ttl });
  }
  await sendAlert(env, text);
}

async function checkResponse(env, res) {
  const failKey = `failing:${env.REPO}`;
  if (res.status !== 204) {
    const body = (await res.text()).slice(0, 300);
    const hint = res.status === 401 ? "The GitHub token is expired or revoked."
      : res.status === 403 || res.status === 404 ? "The GitHub token lacks access to this repository or workflow."
      : "GitHub may be having problems.";
    if (env.ALERTS) await env.ALERTS.put(failKey, String(res.status));
    await alertOnce(env, `alert:${env.REPO}:${res.status}`, FAILURE_REPEAT_SECONDS,
      `⚠️ Scoutbot trigger for ${env.REPO} failed: HTTP ${res.status}.\n${hint}\n` +
      `No scraper runs start until this is fixed.\n${body}`);
    return;
  }
  if (env.ALERTS && (await env.ALERTS.get(failKey))) {
    await env.ALERTS.delete(failKey);
    await sendAlert(env, `✅ Scoutbot trigger for ${env.REPO} works again.`);
  }
  // e.g. "2027-12-03 10:30:00 UTC"; absent for tokens without an expiry.
  const expiry = res.headers.get("github-authentication-token-expiration");
  if (expiry) {
    const days = (Date.parse(expiry.replace(" UTC", "Z").replace(" ", "T")) - Date.now()) / 86400000;
    if (days < EXPIRY_WARN_DAYS) {
      await alertOnce(env, `expiry:${env.REPO}`, 24 * 3600,
        `⏳ The GitHub token used to trigger ${env.REPO} expires on ${expiry} (${Math.max(0, Math.floor(days))} days). ` +
        `Create a new fine-grained token (this repo only, Actions: read and write) and update the worker's GITHUB_PAT secret.`);
    }
  }
}

// Random jitter 0-45s so the runs do not always start at the same second.
async function triggerWithJitter(env) {
  await scheduler.wait(Math.floor(Math.random() * 46) * 1000);
  await triggerAndCheck(env);
}

async function triggerAndCheck(env) {
  try {
    await checkResponse(env, await triggerWorkflow(env));
  } catch (error) {
    console.log(`Trigger error: ${error}`);
    await alertOnce(env, `alert:${env.REPO}:exception`, FAILURE_REPEAT_SECONDS,
      `⚠️ Scoutbot trigger for ${env.REPO} could not reach GitHub: ${error}`);
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(triggerWithJitter(env));
  },
  // Manual trigger: no jitter, because work after an HTTP response is cancelled after 30s.
  async fetch(request, env) {
    await triggerAndCheck(env);
    return new Response(`Triggered ${env.REPO}.`);
  },
};
