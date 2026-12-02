#!/usr/bin/env python3
"""Email a published kevinjmagnan.com post to everyone on the site's Plunk list.

    python3 scripts/announce_post.py <slug>                      dry run: checks, recipient count, the email
    python3 scripts/announce_post.py <slug> --test you@email.com  create a draft campaign, send one test copy
    python3 scripts/announce_post.py <slug> --send                send it, after you type the slug to confirm

<slug> is the post's short address: kevinjmagnan.com/<slug>/ (the `permalink` in _posts/).

It sends a Plunk MARKETING campaign to audience ALL: every subscribed contact in the site's own
Plunk project. Plunk skips anyone who unsubscribed and adds the unsubscribe link itself.

Guards, in order:
  - the post exists in _posts/, isn't held (status "held" or published: false), and is live
    at its URL (200 and the gated layout);
  - no campaign named "post:<slug>" has already been sent (one announcement per post);
  - --send asks you to type the slug before anything goes out. There is no flag to skip that.

The Plunk secret key comes from PLUNK_SECRET_KEY, else macOS Keychain PLUNK_SECRET_KEY_WEBSITE.
The sender, name, and reply-to come from wrangler.jsonc vars, the same ones the Worker uses.
"""
import argparse, html, json, os, pathlib, re, subprocess, sys, urllib.error, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = "https://kevinjmagnan.com"
PLUNK = "https://next-api.useplunk.com"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


# ---------------------------------------------------------------- the post
def front_matter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    fm = {}
    for line in m.group(1).splitlines():
        km = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if not km:
            continue
        k, v = km.group(1), km.group(2).strip()
        if v.startswith('"'):
            try:
                v = json.loads(v)
            except ValueError:
                v = v.strip('"')
        fm[k] = v
    return fm


def find_post(slug):
    for f in sorted((ROOT / "_posts").glob("*.md")):
        fm = front_matter(f.read_text())
        if str(fm.get("permalink", "")).strip("/") == slug:
            return f, fm
    return None, None


def post_problems(fm):
    out = []
    if fm.get("status") == "held":
        out.append('status is "held": the privacy check stopped it; clear the hold first')
    if str(fm.get("published", "")).lower() == "false":
        out.append("published: false, so the post isn't on the site")
    for k in ("title", "dek"):
        if not fm.get(k):
            out.append(f"front matter has no {k}")
    return out


def live_check(slug, opener=urllib.request.urlopen):
    url = f"{SITE}/{slug}/"
    try:
        with opener(urllib.request.Request(url, headers={"user-agent": "kjm-announce/1"}), timeout=20) as r:
            body = r.read().decode("utf-8", "replace")
            return r.status == 200 and 'class="gated' in body
    except urllib.error.URLError:
        return False


# ---------------------------------------------------------------- the email
def subject_for(fm):
    return fm["title"]


def body_for(slug, fm):
    """Short and plain: what the post is, one link, the TikTok it came from. Plunk adds the
    unsubscribe footer to MARKETING campaigns."""
    url = f"{SITE}/{slug}/"
    title, dek = html.escape(fm["title"]), html.escape(fm["dek"])
    parts = [
        f'<p>New post: <a href="{url}">{title}</a></p>',
        f"<p>{dek}</p>",
        f'<p><a href="{url}">Read it on kevinjmagnan.com</a></p>',
    ]
    tiktok = fm.get("tiktok_url", "")
    if re.match(r"^https://www\.tiktok\.com/@vibewithkevin/video/\d+$", tiktok):
        parts.append(f'<p>It started as a TikTok, if you\'d rather watch: <a href="{tiktok}">the original video</a>.</p>')
    parts.append("<p>Kevin</p>")
    return "\n".join(parts)


def sender():
    """PLUNK_FROM, PLUNK_FROM_NAME, PLUNK_REPLY_TO from wrangler.jsonc vars."""
    text = (ROOT / "wrangler.jsonc").read_text()
    def var(name):
        m = re.search(rf'"{name}"\s*:\s*"([^"]+)"', text)
        return m.group(1) if m else None
    frm = var("PLUNK_FROM")
    if not frm:
        sys.exit("wrangler.jsonc has no PLUNK_FROM var")
    return frm, var("PLUNK_FROM_NAME") or "Kevin Magnan", var("PLUNK_REPLY_TO")


# ---------------------------------------------------------------- Plunk
def plunk_key():
    k = os.environ.get("PLUNK_SECRET_KEY")
    if k:
        return k
    r = subprocess.run(["security", "find-generic-password", "-s", "PLUNK_SECRET_KEY_WEBSITE", "-w"],
                       capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        sys.exit("no Plunk key: set PLUNK_SECRET_KEY or add Keychain item PLUNK_SECRET_KEY_WEBSITE")
    return r.stdout.strip()


def api(key, method, path, body=None, opener=urllib.request.urlopen):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(PLUNK + path, data=data, method=method,
                                 headers={"authorization": f"Bearer {key}", "content-type": "application/json"})
    try:
        with opener(req, timeout=30) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        sys.exit(f"Plunk {method} {path} failed: {e.code} {e.read().decode()[:300]}")


MAX_PAGES = 200


def list_all(key, path, params=None, opener=urllib.request.urlopen):
    """Every item of a paged Plunk list. Exits on a response with no data list or more pages
    than MAX_PAGES, so a guard never reads a partial list as the whole one."""
    items, cursor = [], ""
    for _ in range(MAX_PAGES):
        q = urllib.parse.urlencode({**(params or {}), "limit": 100, **({"cursor": cursor} if cursor else {})})
        page = api(key, "GET", f"{path}?{q}", opener=opener)
        data = page.get("data") if isinstance(page, dict) else None
        if not isinstance(data, list):
            sys.exit(f"Plunk GET {path} returned no data list; stopping")
        items += data
        if not page.get("hasMore") or not page.get("cursor"):
            return items
        cursor = page["cursor"]
    sys.exit(f"Plunk GET {path} has more than {MAX_PAGES} pages; stopping")


def subscribed_count(key, opener=urllib.request.urlopen):
    """Count the subscribed contacts. A count, not a list: nobody's address is printed."""
    return sum(1 for c in list_all(key, "/contacts", opener=opener) if c.get("subscribed"))


def campaign_name(slug):
    return f"post:{slug}"


def existing_campaigns(key, slug, opener=urllib.request.urlopen):
    items = list_all(key, "/campaigns", {"search": campaign_name(slug)}, opener=opener)
    return [c for c in items if c.get("name") == campaign_name(slug)]


def draft_campaign(key, slug, fm, opener=urllib.request.urlopen):
    """Reuse this post's DRAFT campaign if one exists (updated to the current copy), else create one."""
    frm, name, reply = sender()
    payload = {"name": campaign_name(slug), "description": f"{SITE}/{slug}/",
               "subject": subject_for(fm), "body": body_for(slug, fm),
               "from": frm, "fromName": name, "replyTo": reply,
               "type": "MARKETING", "audienceType": "ALL"}
    for c in existing_campaigns(key, slug, opener):
        if c.get("status") == "DRAFT":
            api(key, "PUT", f"/campaigns/{c['id']}", payload, opener=opener)
            return c["id"]
    created = api(key, "POST", "/campaigns", payload, opener=opener)
    return created.get("id") or created.get("data", {}).get("id")


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slug")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--test", metavar="EMAIL", help="send one test copy to this address")
    mode.add_argument("--send", action="store_true", help="send to the whole list (asks you to type the slug)")
    a = ap.parse_args(argv)

    slug = a.slug.strip("/").lower()
    if not SLUG_RE.match(slug):
        sys.exit(f"{a.slug!r} isn't a plain slug")
    path, fm = find_post(slug)
    if not path:
        sys.exit(f"no post in _posts/ has permalink /{slug}/")
    problems = post_problems(fm)
    if problems:
        sys.exit("not announcing:\n- " + "\n- ".join(problems))
    if not live_check(slug):
        sys.exit(f"{SITE}/{slug}/ isn't live with the gated layout yet: deploy first")

    key = plunk_key()
    sent = [c for c in existing_campaigns(key, slug) if c.get("status") in ("SENT", "SENDING", "SCHEDULED")]
    if sent:
        sys.exit(f"already announced: campaign {sent[0].get('id')} is {sent[0].get('status')}")
    n = subscribed_count(key)

    print(f"Post:       {path.relative_to(ROOT)}")
    print(f"URL:        {SITE}/{slug}/")
    print(f"Recipients: {n} subscribed contacts (Plunk skips anyone who unsubscribed)")
    print(f"Subject:    {subject_for(fm)}")
    print("Body:\n" + body_for(slug, fm))

    if a.test:
        cid = draft_campaign(key, slug, fm)
        api(key, "POST", f"/campaigns/{cid}/test", {"email": a.test})
        print(f"\nTest copy sent to {a.test} from draft campaign {cid}. Nothing went to the list.")
        return 0
    if not a.send:
        print("\nDry run: nothing was created or sent. Use --test <email> or --send.")
        return 0

    typed = input(f"\nThis emails {n} people. Type the slug ({slug}) to send: ").strip()
    if typed != slug:
        print("Didn't match. Nothing was sent.")
        return 1
    cid = draft_campaign(key, slug, fm)
    api(key, "POST", f"/campaigns/{cid}/send", {})
    print(f"Sent: campaign {cid} is queued in Plunk. Stats: GET /campaigns/{cid}/stats or the Plunk dashboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
