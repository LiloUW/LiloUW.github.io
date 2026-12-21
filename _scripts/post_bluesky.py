#!/usr/bin/env python3
"""Announce a published news story on Bluesky.

Usage:
  python3 _scripts/post_bluesky.py _posts/<story>.md --text "Post text"            # preview only
  python3 _scripts/post_bluesky.py _posts/<story>.md --text-file draft.txt --yes   # post it
  python3 _scripts/post_bluesky.py _posts/<story>.md --text "First" --text "Reply"  # a thread

A thread is the first post plus replies to it, at most 4 posts in all (house rule; 2-3 is typical).
Give --text once per post, or separate the posts in a text file with a line holding only "===".

Without --yes nothing is sent: the script prints exactly what would be posted and checks it.
With --yes it posts, prints the post's link, and records it in the story's front matter
(`social: bluesky: <link>`), so the same story is never announced twice (override with --force).

By default the first post is the text plus the story's photo (with its alt text) and no link to the
story (the owner's rule: link the story only when it has more to say than the post). --link adds the
story link to the end of the first post; --embed card shows a link card for the story (title, first
paragraph, photo) instead of the photo.

--video FILE.mp4 --video-alt "..." adds a video. A Bluesky post holds one attachment, so the video goes
on the last post of the thread (or --video-post N); on post 1 it replaces the photo. The video is
uploaded and processed before anything is posted, so a failed upload leaves no half-posted thread.

Login: a Bluesky app password (Settings > Privacy and security > App passwords), kept in the macOS
Keychain under the service name "pozzo-site-bluesky" with the handle as the account:
  security add-generic-password -s pozzo-site-bluesky -a <handle> -w
(the command asks for the password, so it never appears in the shell history). BLUESKY_HANDLE and
BLUESKY_APP_PASSWORD environment variables are used instead when set (e.g. in GitHub Actions).
See docs/HOW_TO.md, "Announce a story on social media".
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

SITE = "https://pozzorg.com"
PDS = os.environ.get("BLUESKY_PDS", "https://bsky.social")
KEYCHAIN_SERVICE = "pozzo-site-bluesky"
MAX_CHARS = 300          # Bluesky's limit (in graphemes; code points are a close, safe count here)
MAX_POSTS = 4            # house rule: a thread is at most 4 posts (docs/SITE_GUIDE.md, Social media posts)
MAX_BLOB = 950_000       # Bluesky rejects images over about 976 kB
MAX_VIDEO = 50_000_000   # stay well under Bluesky's video size limit
VIDEO_HOST = "https://video.bsky.app"
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def fail(msg):
    sys.exit(f"error: {msg}")


# ---------- the story ----------

def read_story(path):
    """Front matter (top-level scalar keys only), body, and the story's web address."""
    text = open(path, encoding="utf-8").read()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        fail(f"{path} has no front matter")
    fm = {}
    for line in m.group(1).splitlines():
        k = re.match(r"([A-Za-z_]+):\s*(.*)$", line)
        if k and not line.startswith(" "):
            v = k.group(2).split(" #")[0].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            fm[k.group(1)] = v
    name = os.path.basename(path)
    d = re.match(r"(\d{4})-\d{2}-\d{2}-(.+)\.md$", name)
    if not d:
        fail(f"{name} is not named YYYY-MM-DD-slug.md")
    url = f"{SITE}/news/{d.group(1)}/{d.group(2)}/"
    posted = re.search(r"^\s+bluesky:\s*(\S+)", m.group(1), re.M)
    return fm, m.group(2), url, posted.group(1) if posted else None


def summary(body, limit=280):
    """The story's first paragraph as plain text, for the link card."""
    para = next((p for p in body.strip().split("\n\n") if p.strip() and not p.lstrip().startswith("<")), "")
    para = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", para)          # [text](link) -> text
    para = re.sub(r"[*_`]", "", " ".join(para.split()))
    return para if len(para) <= limit else para[:limit - 1].rsplit(" ", 1)[0] + "…"


def image_bytes(rel):
    """The story image as JPEG bytes under Bluesky's size limit, and its width and height."""
    path = os.path.join(REPO, rel.lstrip("/"))
    if not os.path.exists(path):
        fail(f"image not found: {rel}")
    data = open(path, "rb").read()
    if len(data) > MAX_BLOB:      # re-encode a smaller copy (macOS sips); the site's file is untouched
        tmp = os.path.join(tempfile.mkdtemp(), "post.jpg")
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "75", "-Z", "1200", path,
                        "--out", tmp], check=True, capture_output=True)
        data = open(tmp, "rb").read()
    w = h = None
    try:
        out = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path], capture_output=True, text=True).stdout
        w, h = (int(x) for x in re.findall(r"pixel(?:Width|Height): (\d+)", out))
    except (ValueError, OSError):
        pass
    return data, w, h


def is_live(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=20) as r:
            return r.status == 200
    except (urllib.error.URLError, TimeoutError):
        return False


# ---------- Bluesky ----------

def credentials():
    handle, password = os.environ.get("BLUESKY_HANDLE"), os.environ.get("BLUESKY_APP_PASSWORD")
    if handle and password:
        return handle, password
    r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-g"], capture_output=True, text=True)
    acct = re.search(r'"acct"<blob>="([^"]+)"', r.stdout + r.stderr)
    pw = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"], capture_output=True, text=True)
    if not acct or pw.returncode:
        fail(f'no Bluesky login found. Store an app password with:\n  security add-generic-password -s {KEYCHAIN_SERVICE} -a <handle> -w')
    return acct.group(1), pw.stdout.strip()


def xrpc(method, token=None, body=None, raw=None, ctype="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(f"{PDS}/xrpc/{method}", data=data, method="POST")
    req.add_header("Content-Type", ctype)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        fail(f"{method} failed ({e.code}): {e.read().decode(errors='replace')}")


def call(url, token, raw=None, ctype=None):
    """GET (or POST raw bytes) and return (HTTP status, parsed JSON)."""
    req = urllib.request.Request(url, data=raw, method="POST" if raw is not None else "GET")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(detail)
        except ValueError:
            return e.code, {"error": detail[:300]}


def service_token(token, aud, lxm):
    """A short-lived token that lets the video service act for the account, for one method only."""
    q = urllib.parse.urlencode({"aud": aud, "lxm": lxm, "exp": int(time.time()) + 1500})
    status, r = call(f"{PDS}/xrpc/com.atproto.server.getServiceAuth?{q}", token)
    if status != 200:
        fail(f"getServiceAuth failed ({status}): {r}")
    return r["token"]


def upload_video(sess, path):
    """Upload an MP4 to Bluesky's video service, wait for processing, and return its blob."""
    pds = next((s["serviceEndpoint"] for s in sess.get("didDoc", {}).get("service", []) if s.get("id") == "#atproto_pds"), PDS)
    auth = service_token(sess["accessJwt"], "did:web:" + urllib.parse.urlparse(pds).netloc, "com.atproto.repo.uploadBlob")
    q = urllib.parse.urlencode({"did": sess["did"], "name": os.path.basename(path)})
    status, r = call(f"{VIDEO_HOST}/xrpc/app.bsky.video.uploadVideo?{q}", auth, open(path, "rb").read(), "video/mp4")
    job = r.get("jobStatus", r)
    if not job.get("jobId"):          # an already uploaded video answers 409 but still gives its jobId
        fail(f"video upload failed ({status}): {r}")
    for _ in range(90):
        if job.get("blob"):
            return job["blob"]
        if job.get("state") == "JOB_STATE_FAILED":
            fail(f"video processing failed: {job.get('error') or job.get('message')}")
        time.sleep(2)
        status, r = call(f"{VIDEO_HOST}/xrpc/app.bsky.video.getJobStatus?" + urllib.parse.urlencode({"jobId": job["jobId"]}), None)
        if status == 200:
            job = r["jobStatus"]
    fail("video processing took too long; nothing was posted")


def video_size(path):
    out = subprocess.run(["mdls", "-name", "kMDItemPixelWidth", "-name", "kMDItemPixelHeight", path], capture_output=True, text=True).stdout
    size = dict(re.findall(r"kMDItemPixel(Width|Height)\s*=\s*(\d+)", out))
    return (int(size["Width"]), int(size["Height"])) if len(size) == 2 else None


def link_facets(text):
    """Make every http(s) link in the text clickable (facets count UTF-8 bytes)."""
    facets = []
    for m in re.finditer(r"https?://[^\s)]+[^\s).,;:!?]", text):
        start = len(text[:m.start()].encode())
        facets.append({"index": {"byteStart": start, "byteEnd": start + len(m.group().encode())},
                       "features": [{"$type": "app.bsky.richtext.facet#link", "uri": m.group()}]})
    return facets


def record_link(story, link):
    """Write `social: bluesky: <link>` into the story's front matter, keeping any other social links."""
    s = open(story, encoding="utf-8").read()
    end = s.index("\n---", 3)
    fm = s[:end]
    if re.search(r"^\s+bluesky:", fm, re.M):
        fm = re.sub(r"^(\s+bluesky:).*$", lambda m: f"{m.group(1)} {link}", fm, count=1, flags=re.M)
    elif re.search(r"^social:", fm, re.M):
        fm = re.sub(r"^social:.*$", f"social:\n  bluesky: {link}", fm, count=1, flags=re.M)
    else:
        fm += f"\nsocial:\n  bluesky: {link}"
    open(story, "w", encoding="utf-8").write(fm + s[end:])


def main():
    ap = argparse.ArgumentParser(description="Announce a news story on Bluesky (preview unless --yes).")
    ap.add_argument("story", help="path to the story, e.g. _posts/2026-12-03-prof-kurihara-visits-the-lab.md")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--text", action="append", help="the post text; repeat for each post of a thread")
    g.add_argument("--text-file", help='file holding the post text; separate thread posts with a line "==="')
    ap.add_argument("--embed", choices=["card", "photo"], default="photo",
                    help="photo: the story's photo with alt text (default); card: link card for the story (title, summary, photo)")
    ap.add_argument("--link", action="store_true", help="with --embed photo, add the story link to the end of the first post")
    ap.add_argument("--video", help="an MP4 to attach to one post of the thread")
    ap.add_argument("--video-alt", help="description of the video for people who can't see it (required with --video)")
    ap.add_argument("--video-post", type=int, help="which post gets the video (default: the last)")
    ap.add_argument("--yes", action="store_true", help="actually post (otherwise preview only)")
    ap.add_argument("--force", action="store_true", help="post even if the story was already announced")
    ap.add_argument("--no-record", action="store_true", help="don't write the post link into the story's front matter")
    a = ap.parse_args()

    fm, body, url, posted = read_story(a.story)
    if a.text is not None:
        texts = [t.strip() for t in a.text]
    else:
        texts = [t.strip() for t in re.split(r"^===\s*$", open(a.text_file, encoding="utf-8").read(), flags=re.M)]
    if a.embed == "photo" and a.link and url not in texts[0]:
        texts[0] = f"{texts[0]}\n\n{url}"
    image = fm.get("image")

    problems = []
    if posted and not a.force:
        problems.append(f"already announced: {posted} (use --force to post again)")
    if len(texts) > MAX_POSTS:
        problems.append(f"{len(texts)} posts; a thread is at most {MAX_POSTS}")
    for i, t in enumerate(texts, 1):
        if len(t) > MAX_CHARS:
            problems.append(f"post {i} is {len(t)} characters; Bluesky allows {MAX_CHARS}")
        if not t:
            problems.append(f"post {i} is empty")
    vpost = (a.video_post or len(texts)) if a.video else None
    if a.video:
        if not a.video.lower().endswith(".mp4") or not os.path.isfile(a.video):
            problems.append(f"--video must be an existing .mp4 file: {a.video}")
        elif os.path.getsize(a.video) > MAX_VIDEO:
            problems.append(f"the video is over {MAX_VIDEO // 1_000_000} MB; compress it first")
        if not a.video_alt:
            problems.append("--video needs --video-alt")
        if not 1 <= vpost <= len(texts):
            problems.append(f"--video-post must be 1 to {len(texts)}")
    if not image and vpost != 1:
        problems.append("the story has no `image` to show")
    live = is_live(url)
    if not live:
        problems.append(f"the story is not live yet at {url} (push it and wait for the deploy)")

    print(f"Story:  {fm.get('title', '?')}\nLink:   {url} ({'live' if live else 'NOT live'})")
    if a.video:
        print(f"Video:  {a.video} on post {vpost}/{len(texts)}\nV. alt: {a.video_alt}")
    if vpost == 1:
        print("Embed:  the video (no photo or card)")
    else:
        print(f"Embed:  {a.embed}" + (f" ({image})" if image else ""))
    if vpost == 1:
        pass
    elif a.embed == "card":
        print(f"Card:   {fm.get('title', '')} / {summary(body)}")
    else:
        print(f"Alt:    {fm.get('image_alt', fm.get('title', ''))}")
    for i, t in enumerate(texts, 1):
        label = f"Post {i}/{len(texts)}" if len(texts) > 1 else "Text"
        print(f"{label} ({len(t)}/{MAX_CHARS}):\n---\n{t}\n---")
    if problems:
        fail("; ".join(problems))
    if not a.yes:
        print("Preview only. Run again with --yes to post.")
        return

    handle, password = credentials()
    sess = xrpc("com.atproto.server.createSession", body={"identifier": handle, "password": password})
    token, did = sess["accessJwt"], sess["did"]
    video = None
    if a.video:
        video = {"$type": "app.bsky.embed.video", "video": upload_video(sess, a.video), "alt": a.video_alt}
        size = video_size(a.video)
        if size:
            video["aspectRatio"] = {"width": size[0], "height": size[1]}
    if vpost != 1:
        data, w, h = image_bytes(image)
        blob = xrpc("com.atproto.repo.uploadBlob", token, raw=data, ctype="image/jpeg")["blob"]
    if vpost == 1:
        embed = video
    elif a.embed == "card":
        embed = {"$type": "app.bsky.embed.external",
                 "external": {"uri": url, "title": fm.get("title", ""), "description": summary(body), "thumb": blob}}
    else:
        img = {"alt": fm.get("image_alt", fm.get("title", "")), "image": blob}
        if w and h:
            img["aspectRatio"] = {"width": w, "height": h}
        embed = {"$type": "app.bsky.embed.images", "images": [img]}
    root = parent = None
    for i, t in enumerate(texts):
        record = {"$type": "app.bsky.feed.post", "text": t, "langs": ["en"],
                  "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")}
        if i == 0:
            record["embed"] = embed           # the link card (or photo) goes on the first post only
        else:
            record["reply"] = {"root": root, "parent": parent}
            if vpost == i + 1:
                record["embed"] = video
        facets = link_facets(t)
        if facets:
            record["facets"] = facets
        res = xrpc("com.atproto.repo.createRecord", token, body={"repo": did, "collection": "app.bsky.feed.post", "record": record})
        ref = {"uri": res["uri"], "cid": res["cid"]}
        root, parent = root or ref, ref
        post_link = f"https://bsky.app/profile/{sess.get('handle', handle)}/post/{res['uri'].rsplit('/', 1)[1]}"
        if i == 0:
            link = post_link
        print(f"Posted {i + 1}/{len(texts)}: {post_link}")

    if not a.no_record:
        record_link(a.story, link)
        print(f"Recorded in {a.story} (commit it so the story isn't announced twice).")


if __name__ == "__main__":
    main()
