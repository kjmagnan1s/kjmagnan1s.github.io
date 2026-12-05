#!/usr/bin/env python3
"""Fail the build if any post or listed page ships without the free email gate.

Rule (Kevin, 2026-12-04): every blog post, past, present, and future, sits
behind the email signup gate. Standalone leave-behind pages listed in
_data/gated_pages.yml must carry it too.

Checks:
  1. _config.yml defaults posts to `gated: true`.
  2. No post in _posts/ opts out with `gated: false`.
  3. Every built post page in _site/ and every listed page contains the gate
     (the #gated-rest block and the gate signup form).

Run after `jekyll build` (it is part of `npm run build:site`), or alone:
  python3 scripts/check_gates.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "_site"
problems = []

# 1. config default
config = (ROOT / "_config.yml").read_text()
defaults = config.split("defaults:", 1)[1] if "defaults:" in config else ""
if not re.search(r'type:\s*"?posts"?[\s\S]*?values:[\s\S]*?gated:\s*true', defaults.split("\n\n")[0] if defaults else ""):
    problems.append("_config.yml: posts must default to `gated: true` under defaults")

# 2. no opt-outs in front matter
for post in sorted((ROOT / "_posts").glob("*.md")):
    text = post.read_text()
    fm = text.split("---", 2)[1] if text.startswith("---") else ""
    if re.search(r"^gated:\s*(false|no|off)\s*$", fm, re.M | re.I):
        problems.append(f"{post.relative_to(ROOT)}: opts out with `gated: false`")

# 3. built output
def has_gate(html: str) -> bool:
    return 'id="gated-rest"' in html and 'class="gate-form"' in html

if SITE.exists():
    posts = 0
    for page in SITE.rglob("*.html"):
        html = page.read_text(errors="ignore")
        if "data-kjm-post" in html:
            posts += 1
            if not has_gate(html):
                problems.append(f"{page.relative_to(ROOT)}: blog post built without the email gate")
    def published(post):
        t = post.read_text()
        fm = t.split("---", 2)[1] if t.startswith("---") else ""
        return not re.search(r"^published:\s*false\s*$", fm, re.M | re.I)
    sources = sum(1 for p in (ROOT / "_posts").glob("*.md") if published(p))
    if posts == 0:
        problems.append("_site/: no built blog posts found; run jekyll build first")
    elif posts != sources:
        problems.append(f"_site/: {posts} pages use the post layout but _posts/ has {sources} posts; every post must use the gated post layout")
    listed = ROOT / "_data" / "gated_pages.yml"
    if listed.exists():
        for line in listed.read_text().splitlines():
            m = re.match(r"^\s*-\s*(\S+)", line)
            if not m:
                continue
            built = SITE / m.group(1)
            if not built.exists():
                problems.append(f"_site/{m.group(1)}: listed in _data/gated_pages.yml but not built")
            elif not has_gate(built.read_text(errors="ignore")):
                problems.append(f"_site/{m.group(1)}: listed in _data/gated_pages.yml but has no email gate")
else:
    problems.append("_site/ is missing; run the build before this check")

if problems:
    print("Email gate check FAILED. Every post and listed page must sit behind the signup gate:")
    for p in problems:
        print(f"  - {p}")
    sys.exit(1)
print(f"Email gate check passed: every built post and listed page is gated.")
