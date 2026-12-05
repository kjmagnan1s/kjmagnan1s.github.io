#!/usr/bin/env python3
"""Fail the build if any post or listed page ships without the free email gate.

Rule (Kevin, 2026-12-04): every blog post, past, present, and future, sits
behind the email signup gate. Standalone leave-behind pages listed in
_data/gated_pages.yml must carry it too.

Checks:
  1. _config.yml defaults posts to `gated: true`.
  2. No post in _posts/ opts out with `gated: false`.
  3. Every built post page in _site/ and every listed page contains the gate:
     a #gated-rest block with text that isn't nested inside a .prose block,
     and a .gate section holding the gate signup form. Posts Jekyll skips
     (published: false, or dated in the future) aren't counted.

Run after `jekyll build` (it is part of `npm run build:site`), or alone:
  python3 scripts/check_gates.py
"""
import re
import sys
from datetime import datetime
from html.parser import HTMLParser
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
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class GateParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.rest_depth = None
        self.rest_nested = False
        self.rest_text = []
        self.form_in_gate = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if a.get("id") == "gated-rest" and self.rest_depth is None:
            self.rest_nested = any("prose" in c for _, c in self.stack)
            self.rest_depth = len(self.stack)
        if tag == "form" and "gate-form" in classes:
            if any(t == "section" and "gate" in c for t, c in self.stack):
                self.form_in_gate = True
        if tag not in VOID:
            self.stack.append((tag, classes))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if self.rest_depth is not None and len(self.stack) <= self.rest_depth:
            self.rest_depth = -1

    def handle_data(self, data):
        if self.rest_depth is not None and self.rest_depth >= 0:
            self.rest_text.append(data)


def has_gate(html: str) -> bool:
    p = GateParser()
    p.feed(html)
    return (
        p.rest_depth is not None
        and not p.rest_nested
        and "".join(p.rest_text).strip() != ""
        and p.form_in_gate
    )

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
        if re.search(r"^published:\s*false\s*$", fm, re.M | re.I):
            return False
        m = re.search(r"^date:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", fm, re.M)
        raw = m.group(1) if m else post.name[:10]
        try:
            when = datetime.fromisoformat(raw)
        except ValueError:
            when = datetime.fromisoformat(raw[:10])
        now = datetime.now(when.tzinfo) if when.tzinfo else datetime.now()
        return when <= now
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
