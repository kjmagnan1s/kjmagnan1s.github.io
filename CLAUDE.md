# kevinjmagnan.com

## Every blog post sits behind the email gate

Kevin's rule (2026-12-04): every blog post, past, present, and future, is behind the free email signup gate. So is every leave-behind or how-to page made for a video.

How it's enforced:

- `_config.yml` defaults every post to `gated: true`. Never set `gated: false`.
- `_layouts/post.html` gates every post. A `<!-- gate -->` marker picks the split point; without one, the first two paragraphs stay open and the rest is gated.
- Standalone pages outside `_posts/` (like `/wrapped/` or `/kit/`-style leave-behinds) must include the gate markup (`#gated-rest`, the `.gate` section with `.gate-form`, `assets/js/turnstile.js`, `assets/js/gate.js`, and the head unlock script from `_layouts/default.html`). Add each one to `_data/gated_pages.yml`.
- `scripts/check_gates.py` runs inside `npm run build:site` and fails the build, so a deploy can't go out, if a post opts out, a post skips the post layout, or a listed page has no gate.

Subscribers skip the gate with the `kjm_sub` flag in localStorage, set on signup or by an emailed link with `?ref=email`. To see what a new visitor sees, use a private window.

## Shipping

Push through the no-mistakes gate (never `git push origin` directly). Deploy with `npm run build:site`, then `npm run deploy`, after checking `wrangler whoami` lists the account in `wrangler.jsonc`.
