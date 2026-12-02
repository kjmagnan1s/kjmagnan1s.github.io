/**
 * Bindings and secrets available to the Worker at runtime.
 * Keep this in sync with wrangler.jsonc.
 */
export interface Env {
  // Static assets built by Jekyll into _site. Used as the fallthrough for
  // anything that is not an /api/* route.
  ASSETS: Fetcher;

  // Workers AI. The compose agent runs typesafe/jev through this binding.
  AI: Ai;

  // Per-IP rate limiters. See wrangler.jsonc for the configured windows.
  CHAT_LIMITER: RateLimit;
  COMPOSE_LIMITER: RateLimit;
  PLAY_LIMITER: RateLimit;
  SUBSCRIBE_LIMITER: RateLimit;

  // Secrets. Set with `wrangler secret put <NAME>`.
  ANTHROPIC_API_KEY: string;
  TYPESAFE_API_KEY?: string;

  // Plunk list for the free kit, the pop-up, and new-page emails. The sender
  // fields are plain vars in wrangler.jsonc; the API key is a secret.
  PLUNK_SECRET_KEY?: string;
  PLUNK_FROM?: string;
  PLUNK_FROM_NAME?: string;
  PLUNK_REPLY_TO?: string;

  // Cloudflare Turnstile on every signup form (assets/js/turnstile.js).
  // TURNSTILE_SECRET is a secret; TURNSTILE_HOSTNAMES is a comma list of the
  // frontend hostnames siteverify may report, set in wrangler.jsonc vars.
  TURNSTILE_SECRET?: string;
  TURNSTILE_HOSTNAMES?: string;
}
