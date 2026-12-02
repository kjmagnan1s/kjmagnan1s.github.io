import type { Env } from "./env";
import { getCorsHeaders } from "./chat";

/**
 * POST /api/subscribe
 *
 * Adds a new email to the kevinjmagnan.com list in Plunk (its own Plunk
 * project, separate from Naperthrill) and sends it one welcome email with the
 * free kit. Addresses already in the project are never changed. The Plunk key lives
 * in the PLUNK_SECRET_KEY secret and never reaches the page.
 *
 * Moved from Beehiiv on 2026-10-27: Beehiiv's free plan has no send API, and
 * Plunk lets new-page announcements go out as campaigns.
 */
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const PLUNK = "https://next-api.useplunk.com";

export const WELCOME_SUBJECT = "Your free kit: Don't start from zero";
export const WELCOME_BODY = [
  "<p>Thanks for signing up.</p>",
  '<p>Here\'s the kit: <a href="https://kevinjmagnan.com/kit/">Don\'t start from zero</a>. It covers the GitHub repos, skills, and plugins I use, and how to turn what you already know into a skill of your own.</p>',
  "<p>When I put up a new page, I'll email it to you.</p>",
  "<p>Kevin</p>",
].join("\n");

// Welcome for signups from a post's email gate (assets/js/gate.js). `slug` has
// already passed the plain-slug check in handleSubscribe, so it is safe in a URL.
export const GATE_WELCOME_SUBJECT = "You're in. Here's the full post.";
export function gateWelcomeBody(slug: string): string {
  const url = `https://kevinjmagnan.com/${slug}/`;
  return [
    "<p>Thanks for signing up.</p>",
    `<p>Here's the full post, so you can come back to it anytime: <a href="${url}">kevinjmagnan.com/${slug}</a></p>`,
    "<p>You can read every other post on the site now too. If a post asks for your email on another phone or laptop, type in this same address and you'll get the whole thing.</p>",
    '<p>I also made a free kit called <a href="https://kevinjmagnan.com/kit/">Don\'t start from zero</a>. It covers the GitHub repos, skills, and plugins I use, and how to turn what you already know into a skill of your own.</p>',
    "<p>You're on my email list now, so I'll email you every new post.</p>",
    "<p>Kevin</p>",
  ].join("\n");
}

const SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify";
export const TURNSTILE_ACTION = "subscribe";

export async function turnstileOk(token: unknown, request: Request, env: Env): Promise<boolean> {
  const hostnames = new Set(
    (env.TURNSTILE_HOSTNAMES ?? "").split(",").map((h) => h.trim()).filter(Boolean),
  );
  if (!env.TURNSTILE_SECRET || hostnames.size === 0) {
    console.error("turnstile not configured");
    return false;
  }
  if (typeof token !== "string" || token.length === 0 || token.length > 2048) return false;
  const form = new URLSearchParams({ secret: env.TURNSTILE_SECRET, response: token });
  const ip = request.headers.get("CF-Connecting-IP");
  if (ip) form.set("remoteip", ip);
  try {
    const res = await fetch(SITEVERIFY, { method: "POST", body: form, signal: AbortSignal.timeout(10_000) });
    if (!res.ok) throw new Error(`siteverify ${res.status}`);
    const r = (await res.json()) as { success?: boolean; action?: string; hostname?: string };
    return r.success === true && r.action === TURNSTILE_ACTION && hostnames.has(r.hostname ?? "");
  } catch (err) {
    console.error("turnstile siteverify failed", String(err));
    return false;
  }
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}

const MAX_LOOKUP_PAGES = 5;

/** "present" if the exact address exists in any state, "absent" if every
 * matching page was read and it isn't there, "unknown" if the matches ran past
 * the page cap, "error" if Plunk failed. */
async function findContact(email: string, headers: Record<string, string>): Promise<"present" | "absent" | "unknown" | "error"> {
  let cursor = "";
  for (let page = 0; page < MAX_LOOKUP_PAGES; page++) {
    const url = `${PLUNK}/contacts?search=${encodeURIComponent(email)}&limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`;
    const res = await fetch(url, { headers });
    if (!res.ok) {
      console.error("plunk contact lookup failed", res.status, await res.text());
      return "error";
    }
    const body = (await res.json()) as { data?: { email?: string }[]; hasMore?: boolean; cursor?: string | null };
    if ((body.data ?? []).some((c) => (c.email ?? "").toLowerCase() === email)) return "present";
    if (!body.hasMore || !body.cursor) return "absent";
    cursor = body.cursor;
  }
  return "unknown";
}

export async function handleSubscribe(request: Request, env: Env): Promise<Response> {
  if (request.method !== "POST") return json({ ok: false, error: "method" }, 405);
  if (!getCorsHeaders(request.headers.get("Origin"), request.url)) {
    return json({ ok: false, error: "origin" }, 403);
  }

  const { success } = await env.SUBSCRIBE_LIMITER.limit({
    key: request.headers.get("CF-Connecting-IP") ?? "anon",
  });
  if (!success) return json({ ok: false, error: "rate_limited" }, 429);

  let data: { email?: unknown; company?: unknown; source?: unknown; medium?: unknown; turnstile?: unknown };
  try {
    data = await request.json();
  } catch {
    return json({ ok: false, error: "bad_request" }, 400);
  }

  // Honeypot: people never see this field, bots fill it in. Answer as if it
  // worked so the bot has nothing to learn from.
  if (data.company) return json({ ok: true });

  const email = String(data.email ?? "").trim().toLowerCase();
  if (!EMAIL_RE.test(email) || email.length > 254) {
    return json({ ok: false, error: "invalid_email" }, 400);
  }

  // Turnstile (assets/js/turnstile.js): every signup carries a single-use
  // token that Cloudflare must confirm before anything reaches Plunk. Fails
  // closed: no secret, no token, a network error, or a wrong action or
  // hostname all answer 403 and change nothing.
  if (!(await turnstileOk(data.turnstile, request, env))) {
    return json({ ok: false, error: "bot_check" }, 403);
  }

  // Optional page slug from the leave-behind pop-up (assets/js/leave-behind.js),
  // so each contact records which page brought them. Anything that isn't a
  // plain slug is dropped, never echoed.
  const rawSource = typeof data.source === "string" ? data.source : "";
  const source = /^[a-z0-9][a-z0-9/-]{0,39}$/.test(rawSource) ? rawSource : "";
  // "gate" comes from the email gate on posts (assets/js/gate.js). Any other
  // value falls back to the old leave-behind/website split.
  const medium = data.medium === "gate" ? "gate" : source ? "leave-behind" : "website";

  if (!env.PLUNK_SECRET_KEY || !env.PLUNK_FROM) {
    return json({ ok: false, error: "not_configured" }, 503);
  }
  const headers = {
    authorization: `Bearer ${env.PLUNK_SECRET_KEY}`,
    "content-type": "application/json",
  };

  // Existing contacts are left exactly as they are, in any state. Re-submitting
  // an address must never re-subscribe someone who opted out, or overwrite when
  // and where they first signed up. The response is the same either way, so
  // the form doesn't reveal who is on the list. Someone who unsubscribed and
  // wants back in uses the resubscribe link in Plunk's footer.
  // Plunk's search is a substring match, so page through every hit looking
  // for the exact address. If the lookup can't finish (an error, or more
  // pages than we're willing to read), fail closed: report ok, change nothing.
  const lookup = await findContact(email, headers);
  if (lookup === "error") return json({ ok: false, error: "upstream" }, 502);
  if (lookup !== "absent") return json({ ok: true });

  const res = await fetch(`${PLUNK}/contacts`, {
    method: "POST",
    headers,
    body: JSON.stringify({
      email,
      subscribed: true,
      data: {
        list: "kevinjmagnan.com",
        utm_source: "kevinjmagnan.com",
        utm_medium: medium,
        utm_campaign: source || "dont-start-from-zero",
        signed_up_at: new Date().toISOString(),
      },
    }),
  });
  if (!res.ok) {
    console.error("plunk contact upsert failed", res.status, await res.text());
    return json({ ok: false, error: "upstream" }, 502);
  }

  let isNew = res.status === 201;
  try {
    const body = (await res.json()) as { _meta?: { isNew?: boolean } };
    if (typeof body?._meta?.isNew === "boolean") isNew = body._meta.isNew;
  } catch {
    /* keep the status-code answer */
  }

  if (isNew) {
    const sent = await fetch(`${PLUNK}/v1/send`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        to: email,
        subject: medium === "gate" && source ? GATE_WELCOME_SUBJECT : WELCOME_SUBJECT,
        body: medium === "gate" && source ? gateWelcomeBody(source) : WELCOME_BODY,
        from: { name: env.PLUNK_FROM_NAME || "Kevin Magnan", email: env.PLUNK_FROM },
        reply: env.PLUNK_REPLY_TO || undefined,
      }),
    });
    // The signup already worked; a failed welcome is logged, not shown.
    if (!sent.ok) console.error("plunk welcome failed", sent.status, await sent.text());
  }
  return json({ ok: true });
}
