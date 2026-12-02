#!/usr/bin/env python3
"""Email a published kevinjmagnan.com post to everyone on the site's Plunk list.

    python3 scripts/announce_post.py <slug>                      dry run: checks, recipient count, the email
    python3 scripts/announce_post.py <slug> --test you@email.com  create a draft campaign, send one test copy
    python3 scripts/announce_post.py <slug> --send                send it, after you type the slug to confirm
    ... --audience engaged | rest | all                           who gets it (default: all)

Audiences:
  all       every subscribed contact.
  engaged   subscribed contacts who opened or clicked any email from this project. Send this first:
            engaged readers rarely mark mail as spam, which protects the sender reputation.
  rest      the subscribed contacts the engaged send left out. Needs the engaged send first.
engaged and rest each become a STATIC Plunk segment named "announce:<audience>:<slug>", fixed when
the campaign is created, so no one gets the same post from both. A post sent to "all" can't be sent
again to any audience, and an engaged or rest send blocks a later "all" send.

<slug> is the post's short address: kevinjmagnan.com/<slug>/ (the `permalink` in _posts/).

It sends a Plunk MARKETING campaign in the site's own Plunk project: to audience ALL for "all",
else to the audience's segment. Plunk skips anyone who unsubscribed and adds the unsubscribe link itself.

Guards, in order:
  - the post exists in _posts/, isn't held (status "held" or published: false), and is live
    at its URL (200 and the gated layout);
  - no campaign for this post ("post:<slug>", or "post:<slug>:<audience>" for engaged and rest)
    blocks this audience (see Audiences above);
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
    unsubscribe footer to MARKETING campaigns. The post links carry ?ref=email so the gate opens
    without asking a subscriber for their email again (_layouts/default.html)."""
    url = f"{SITE}/{slug}/?ref=email"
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


AUDIENCES = ("all", "engaged", "rest")
SENT_STATES = ("SENT", "SENDING", "SCHEDULED")


def campaign_name(slug, audience="all"):
    return f"post:{slug}" if audience == "all" else f"post:{slug}:{audience}"


def segment_name(slug, audience):
    return f"announce:{audience}:{slug}"


def existing_campaigns(key, slug, audience="all", opener=urllib.request.urlopen):
    items = list_all(key, "/campaigns", {"search": campaign_name(slug, audience)}, opener=opener)
    return [c for c in items if c.get("name") == campaign_name(slug, audience)]


def sent_audiences(key, slug, opener=urllib.request.urlopen):
    """The audiences this post already went to (sent, sending, or scheduled)."""
    names = {campaign_name(slug, a): a for a in AUDIENCES}
    items = list_all(key, "/campaigns", {"search": f"post:{slug}"}, opener=opener)
    return {names[c["name"]] for c in items if c.get("name") in names and c.get("status") in SENT_STATES}


def send_blocker(audience, sent):
    """Why this audience can't be sent now, or None."""
    if "all" in sent:
        return "this post already went to everyone"
    if audience in sent:
        return f"this post already went to the {audience} audience"
    if audience == "all" and sent:
        return f"this post already went to {', '.join(sorted(sent))}; send 'rest' instead of 'all'"
    if audience == "rest" and "engaged" not in sent:
        return "send to 'engaged' first; 'rest' is whoever that send left out"
    return None


def contact_engaged(key, contact_id, opener=urllib.request.urlopen):
    page = api(key, "GET", f"/events/contact/{contact_id}", opener=opener)
    events = page if isinstance(page, list) else page.get("events", page.get("data", []))
    return any(e.get("name") in ("email.open", "email.click") for e in events)


def subscribed_contacts(key, opener=urllib.request.urlopen):
    return [c for c in list_all(key, "/contacts", opener=opener) if c.get("subscribed")]


def segment_by_name(key, name, opener=urllib.request.urlopen):
    page = api(key, "GET", "/segments", opener=opener)
    items = page if isinstance(page, list) else page.get("data", [])
    return next((x for x in items if x.get("name") == name), None)


def segment_emails(key, seg_id, opener=urllib.request.urlopen):
    """Every member of a segment. Plunk pages these by page/pageSize and reports the member
    total; a reply without a data list or a total exits rather than read as the whole segment."""
    out, seen = set(), 0
    for page_no in range(1, MAX_PAGES + 1):
        page = api(key, "GET", f"/segments/{seg_id}/contacts?page={page_no}&pageSize=100", opener=opener)
        data = page.get("data") if isinstance(page, dict) else None
        total = page.get("total") if isinstance(page, dict) else None
        if not isinstance(data, list) or not isinstance(total, int):
            sys.exit(f"Plunk segment {seg_id} returned no data list or total; stopping")
        out |= {(c.get("email") or "").lower() for c in data}
        seen += len(data)
        if not data or seen >= total:
            return out
    sys.exit(f"Plunk segment {seg_id} has more than {MAX_PAGES} pages; stopping")


def audience_emails(key, slug, audience, opener=urllib.request.urlopen):
    """The subscribed addresses this audience covers right now. Not printed, only counted."""
    subs = subscribed_contacts(key, opener)
    if audience == "all":
        return {c["email"].lower() for c in subs}
    if audience == "engaged":
        return {c["email"].lower() for c in subs if contact_engaged(key, c["id"], opener)}
    seg = segment_by_name(key, segment_name(slug, "engaged"), opener)
    if not seg:
        sys.exit("no engaged segment for this post: send to 'engaged' first")
    got = segment_emails(key, seg["id"], opener)
    return {c["email"].lower() for c in subs} - got


def set_segment(key, slug, audience, emails, opener=urllib.request.urlopen):
    """Make the post's STATIC segment hold exactly these addresses; returns its id."""
    name = segment_name(slug, audience)
    seg = segment_by_name(key, name, opener)
    if not seg:
        seg = api(key, "POST", "/segments", {"name": name, "type": "STATIC",
                                             "description": f"{audience} audience for {SITE}/{slug}/"}, opener=opener)
        seg = seg.get("data", seg)
    have = segment_emails(key, seg["id"], opener)
    extra, missing = sorted(have - emails), sorted(emails - have)
    for i in range(0, len(extra), 500):
        api(key, "DELETE", f"/segments/{seg['id']}/members", {"emails": extra[i:i + 500]}, opener=opener)
    for i in range(0, len(missing), 500):
        api(key, "POST", f"/segments/{seg['id']}/members", {"emails": missing[i:i + 500]}, opener=opener)
    return seg["id"]


def draft_campaign(key, slug, fm, audience="all", emails=None, opener=urllib.request.urlopen):
    """Reuse this post's DRAFT campaign for the audience if one exists (updated to the current copy
    and audience), else create one. engaged and rest get their STATIC segment filled first."""
    frm, name, reply = sender()
    payload = {"name": campaign_name(slug, audience), "description": f"{SITE}/{slug}/",
               "subject": subject_for(fm), "body": body_for(slug, fm),
               "from": frm, "fromName": name, "replyTo": reply,
               "type": "MARKETING", "audienceType": "ALL"}
    if audience != "all":
        payload.update(audienceType="SEGMENT", segmentId=set_segment(key, slug, audience, emails, opener))
    for c in existing_campaigns(key, slug, audience, opener):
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
    mode.add_argument("--send", action="store_true", help="send to the audience (asks you to type the slug)")
    ap.add_argument("--audience", choices=AUDIENCES, default="all", help="who gets it (default: all)")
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
    blocked = send_blocker(a.audience, sent_audiences(key, slug))
    if blocked:
        sys.exit(f"not sending to {a.audience}: {blocked}")
    emails = audience_emails(key, slug, a.audience)
    n = len(emails)

    print(f"Post:       {path.relative_to(ROOT)}")
    print(f"URL:        {SITE}/{slug}/")
    print(f"Audience:   {a.audience}: {n} subscribed contacts (Plunk skips anyone who unsubscribes before it sends)")
    print(f"Subject:    {subject_for(fm)}")
    print("Body:\n" + body_for(slug, fm))

    if a.test:
        cid = draft_campaign(key, slug, fm, a.audience, emails)
        api(key, "POST", f"/campaigns/{cid}/test", {"email": a.test})
        print(f"\nTest copy sent to {a.test} from draft campaign {cid}. Nothing went to the list.")
        return 0
    if not a.send:
        print("\nDry run: nothing was created or sent. Use --test <email> or --send.")
        return 0

    if n == 0:
        print("\nNo one is in this audience. Nothing was sent.")
        return 1
    typed = input(f"\nThis emails {n} people ({a.audience}). Type the slug ({slug}) to send: ").strip()
    if typed != slug:
        print("Didn't match. Nothing was sent.")
        return 1
    cid = draft_campaign(key, slug, fm, a.audience, emails)
    api(key, "POST", f"/campaigns/{cid}/send", {})
    print(f"Sent: campaign {cid} is queued in Plunk. Stats: GET /campaigns/{cid}/stats or the Plunk dashboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
