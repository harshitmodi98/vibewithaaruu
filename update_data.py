#!/usr/bin/env python3
"""Refresh data.json for the Vibe With Aaruu website.

Runs every morning from .github/workflows/update-data.yml (or by hand: `python3 update_data.py`).
Uses only the Python standard library.

Sources, in order of preference:
  1. YouTube Data API v3, if a YT_API_KEY environment variable / repo secret is set (most reliable).
  2. The public channel RSS feed (latest 15 uploads + their view counts) and the public
     /about page (subscribers, total views, video count).
Anything that can't be fetched keeps its previous value from data.json, so the site never breaks.
"""
import json
import os
import re
import time
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

CHANNEL_ID = "UCn8Y2matnBkIhIDxKgu2R6w"
HANDLE = "@VibeWithAaruu"
DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}


def get(url, timeout=25):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def is_short(video_id):
    """YouTube serves /shorts/<id> with 200 for Shorts and redirects normal videos to /watch."""
    opener = urllib.request.build_opener(NoRedirect)
    try:
        r = opener.open(urllib.request.Request(f"https://www.youtube.com/shorts/{video_id}", headers=UA, method="HEAD"), timeout=15)
        return r.status == 200
    except urllib.error.HTTPError as e:
        return False if e.code in (301, 302, 303, 307, 308) else None
    except Exception:
        return None


def parse_count(text):
    """'66.9K subscribers' -> 66900, '58,192,423 views' -> 58192423, '251 videos' -> 251."""
    m = re.search(r"([\d.,]+)\s*([KMB]?)", text or "")
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    return int(round(n * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)]))


def from_api(key):
    base = "https://www.googleapis.com/youtube/v3/"
    ch = json.loads(get(base + "channels?" + urllib.parse.urlencode({"part": "statistics,contentDetails", "id": CHANNEL_ID, "key": key})))["items"][0]
    st = ch["statistics"]
    stats = {"subscribers": int(st["subscriberCount"]), "views": int(st["viewCount"]), "videos": int(st["videoCount"])}
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = json.loads(get(base + "playlistItems?" + urllib.parse.urlencode({"part": "contentDetails", "playlistId": uploads, "maxResults": 15, "key": key})))
    ids = [i["contentDetails"]["videoId"] for i in pl["items"]]
    vids = json.loads(get(base + "videos?" + urllib.parse.urlencode({"part": "snippet,statistics,contentDetails", "id": ",".join(ids), "key": key})))
    latest = []
    for v in vids["items"]:
        dur = v["contentDetails"]["duration"]  # e.g. PT45S, PT2M10S
        m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur)
        secs = sum(int(x or 0) * f for x, f in zip(m.groups(), (3600, 60, 1))) if m else 0
        latest.append({"id": v["id"], "title": v["snippet"]["title"], "published": v["snippet"]["publishedAt"],
                       "views": int(v["statistics"].get("viewCount", 0)), "short": secs <= 180})
    latest.sort(key=lambda x: x["published"], reverse=True)
    return stats, latest


def from_public():
    stats, latest = {}, []
    try:
        about = get(f"https://www.youtube.com/{HANDLE}/about")
        for key, field in (("subscriberCountText", "subscribers"), ("viewCountText", "views"), ("videoCountText", "videos")):
            m = re.search(r'"%s":"([^"]+)"' % key, about)
            if m and parse_count(m.group(1)):
                stats[field] = parse_count(m.group(1))
    except Exception as e:
        print("about page failed:", e, file=sys.stderr)
    try:
        ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015", "media": "http://search.yahoo.com/mrss/"}
        root = ET.fromstring(get(f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"))
        for e in root.findall("a:entry", ns):
            vid = e.find("yt:videoId", ns).text
            st = e.find("media:group/media:community/media:statistics", ns)
            latest.append({"id": vid, "title": e.find("a:title", ns).text, "published": e.find("a:published", ns).text,
                           "views": int(st.get("views", 0)) if st is not None else 0, "short": is_short(vid)})
    except Exception as e:
        print("rss failed:", e, file=sys.stderr)
    return stats, latest


# ---------------------------------------------------------------- 10K+ club
CLUB_MIN = 10_000
# videos we already know about; the archive in data.json grows from here every day
SEED = {
    "AUoMR9zm7pA": 1, "B5wpAdjEcB4": 1, "7l2O_Bl3BAs": 1, "kun62Sz8o5o": 1, "krchCujadJk": 1, "52quDx40ugs": 1,
    "1IV5VMACwg8": 1, "Ap_QSd28soA": 1, "r9ecvZ1LzsM": 1, "TLynPbG0J0k": 1, "uwVQSVI1Ehk": 1, "QCGHhoQ2gDQ": 1,
    "uc8Rbaua3fU": 1, "qKnEqYeM85k": 1, "TE1wmRavCnA": 1, "PDvlwdV8BAE": 1, "IUqYtr4QdH4": 1, "guZisNKChoo": 1,
    "CEy6gMPDEC0": 0, "L0aOG0K_DVk": 0, "rkqyRF57fB4": 0, "f0KftHTgdsQ": 0, "c6rJJGntyNI": 0, "4rHig0QSWt8": 0,
    "ah9kLAfMPb0": 0, "fpIZEMr5Vpw": 0, "cGvbLoOb6uc": 0, "h6yglu7Wwgg": 0,
}


def _walk(o, key, out):
    if isinstance(o, dict):
        if key in o:
            out.append(o[key])
        for v in o.values():
            _walk(v, key, out)
    elif isinstance(o, list):
        for v in o:
            _walk(v, key, out)


def _initial_data(html):
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html)
    return json.loads(m.group(1)) if m else {}


def _views(text):
    m = re.search(r"([\d.,]+)\s*([KMB]?)\s*views", text or "")
    return int(round(float(m.group(1).replace(",", "")) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)])) if m else None


def channel_tabs():
    """Latest Shorts and videos from the public channel pages, with view counts."""
    found = {}
    try:
        d = _initial_data(get(f"https://www.youtube.com/{HANDLE}/shorts?hl=en"))
        items = []
        _walk(d, "shortsLockupViewModel", items)
        for x in items:
            vid = x["onTap"]["innertubeCommand"]["reelWatchEndpoint"]["videoId"]
            at = x.get("accessibilityText", "")
            found[vid] = {"title": re.sub(r",\s*[\d.,]+\s*[KMB]?\s*views.*$", "", at).strip(), "views": _views(at), "short": True}
    except Exception as e:
        print("shorts tab failed:", e, file=sys.stderr)
    try:
        d = _initial_data(get(f"https://www.youtube.com/{HANDLE}/videos?hl=en"))
        items = []
        _walk(d, "lockupViewModel", items)
        for x in items:
            j = json.dumps(x, ensure_ascii=False)
            vid = x.get("contentId")
            t = re.search(r'"title": \{"content": "((?:[^"\\]|\\.)+)"', j)
            v = re.search(r'"content": "([\d.,]+[KMB]? views)"', j)
            if vid:
                found[vid] = {"title": json.loads('"%s"' % t.group(1)) if t else "", "views": _views(v.group(1)) if v else None, "short": False}
    except Exception as e:
        print("videos tab failed:", e, file=sys.stderr)
    return found


def watch_page(vid):
    """Title and exact view count from a public video page."""
    d = _initial_data(get(f"https://www.youtube.com/watch?v={vid}&hl=en"))
    p = []
    _walk(d, "videoPrimaryInfoRenderer", p)
    if not p:
        return None
    x = p[0]
    title = "".join(r.get("text", "") for r in x.get("title", {}).get("runs", []))
    views = _views(x.get("viewCount", {}).get("videoViewCountRenderer", {}).get("viewCount", {}).get("simpleText", ""))
    return {"title": title, "views": views}


def all_uploads_api(key):
    """Every upload with view counts, via the official YouTube Data API (needs YT_API_KEY)."""
    base = "https://www.googleapis.com/youtube/v3/"
    ch = json.loads(get(base + "channels?" + urllib.parse.urlencode({"part": "contentDetails", "id": CHANNEL_ID, "key": key})))["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while True:
        q = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50, "key": key}
        if token:
            q["pageToken"] = token
        pl = json.loads(get(base + "playlistItems?" + urllib.parse.urlencode(q)))
        ids += [i["contentDetails"]["videoId"] for i in pl["items"]]
        token = pl.get("nextPageToken")
        if not token or len(ids) >= 1000:
            break
    out = {}
    for i in range(0, len(ids), 50):
        vids = json.loads(get(base + "videos?" + urllib.parse.urlencode({"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50]), "key": key})))
        for v in vids["items"]:
            m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", v["contentDetails"]["duration"])
            secs = sum(int(x or 0) * f for x, f in zip(m.groups(), (3600, 60, 1))) if m else 0
            out[v["id"]] = {"title": v["snippet"]["title"], "views": int(v["statistics"].get("viewCount", 0)), "short": secs <= 180,
                            "published": v["snippet"]["publishedAt"]}
    return out


def update_archive(old_archive, latest, key):
    arc = {k: dict(v) for k, v in (old_archive or {}).items()}
    if key:
        try:
            for vid, v in all_uploads_api(key).items():
                arc[vid] = {**arc.get(vid, {}), **v}
            print(f"archive: {len(arc)} videos from YouTube Data API")
            return arc
        except Exception as e:
            print("api archive failed, using public pages:", e, file=sys.stderr)
    for vid, sh in SEED.items():
        arc.setdefault(vid, {"short": bool(sh)})
    for v in latest:
        arc[v["id"]] = {**arc.get(v["id"], {}), "title": v["title"], "views": v["views"], "short": v.get("short"), "published": v["published"]}
    for vid, v in channel_tabs().items():
        cur = arc.get(vid, {})
        arc[vid] = {**cur, **{k: val for k, val in v.items() if val not in (None, "")}}
    # refresh exact counts for anything that could be in (or near) the club, plus anything we know nothing about
    todo = [vid for vid, v in arc.items() if v.get("views") is None or v.get("views", 0) >= 3000]
    for vid in todo[:80]:
        try:
            w = watch_page(vid)
            if w and w["views"] is not None:
                arc[vid] = {**arc[vid], **{k: val for k, val in w.items() if val}}
            if arc[vid].get("short") is None:
                arc[vid]["short"] = is_short(vid)
            time.sleep(1.2)
        except urllib.error.HTTPError as e:
            print("watch page failed for", vid, e, file=sys.stderr)
            if e.code == 429:  # YouTube asked us to slow down: stop for today, keep what we have
                break
        except Exception as e:
            print("watch page failed for", vid, e, file=sys.stderr)
    return arc


def main():
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            old = json.load(f)
    except Exception:
        old = {"channel": {}, "latest": []}

    key = os.environ.get("YT_API_KEY", "").strip()
    stats, latest = {}, []
    if key:
        try:
            stats, latest = from_api(key)
            print("source: YouTube Data API")
        except Exception as e:
            print("api failed, falling back to public pages:", e, file=sys.stderr)
    if not stats or not latest:
        s2, l2 = from_public()
        stats = stats or s2
        latest = latest or l2
        print("source: public RSS + about page")

    # keep previous values for anything we couldn't fetch, and remember Shorts flags we already know
    channel = {**old.get("channel", {}), **stats}
    known = {v["id"]: v.get("short") for v in old.get("latest", [])}
    for v in latest:
        if v.get("short") is None:
            v["short"] = known.get(v["id"])
    latest = latest or old.get("latest", [])

    recent = latest[:10]
    channel["avgRecentViews"] = int(sum(v["views"] for v in recent) / len(recent)) if recent else channel.get("avgRecentViews", 0)

    archive = update_archive(old.get("archive"), latest, key)
    club = sorted(({"id": k, **v} for k, v in archive.items() if (v.get("views") or 0) >= CLUB_MIN), key=lambda x: -x["views"])
    club = [{k: v[k] for k in ("id", "title", "views", "short") if k in v} for v in club]

    new = {"channel": channel, "latest": latest, "club": club, "archive": archive}
    if {k: v for k, v in old.items() if k != "updated"} == new:
        print("no changes")
        return
    new = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **new}
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"updated: {channel.get('subscribers')} subs, {channel.get('views')} views, {channel.get('videos')} videos, {len(latest)} recent uploads, {len(club)} videos in the 10K+ club")


if __name__ == "__main__":
    main()
