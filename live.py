"""Live scans for site visitors: type what you want, get up to 3 judged results.
Rate limited so a public page cannot drain the connector credits.
Nothing a visitor types is written to disk."""
import json
import re
import threading
import time
import urllib.parse
import uuid
from datetime import datetime
from pathlib import Path

LANES = {
    "hackathons": "developer hackathon with prizes open for submissions",
    "scholarships": "scholarship or fellowship open for applications",
    "jobs": "remote job open to worldwide candidates",
}
# The three one-click examples on the page. Their results are pre-computed so a
# judge sees a real answer instantly. KEEP IN SYNC with the chips in web/index.html
# (a unit test checks this).
EXAMPLES = [
    {"label": "AI hackathons", "lane": "hackathons",
     "keywords": "AI agents, online, open worldwide",
     "about": "Self-taught developer building AI agents in Python"},
    {"label": "CS scholarships", "lane": "scholarships",
     "keywords": "fully funded computer science masters, international students",
     "about": "Computer science student"},
    {"label": "Remote junior jobs", "lane": "jobs",
     "keywords": "remote junior Python developer open worldwide",
     "about": "Self-taught developer"},
]
JOBS, TIMES, IP_TIMES = {}, [], {}
CACHE = {}               # key -> {"items": [...], "at": epoch}; memory only, except examples
CACHE_TTL = 3600         # typed queries: reuse an identical result for an hour (saves credits)
EXAMPLE_TTL = 3 * 86400  # example results stay valid for days
REFRESH_AFTER = 20 * 3600
LOCK = threading.Lock()


def _json(h, code, obj):
    body = json.dumps(obj).encode()
    h.send_response(code)
    h.send_header("Content-Type", "application/json")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


def _clean(v, n):
    return re.sub(r"[\x00-\x1f<>]", " ", str(v or "")).strip()[:n]


def _key(lane, about, keywords):
    return f"{lane}|{keywords.strip().lower()}|{about.strip().lower()}"


EXAMPLE_KEYS = {_key(e["lane"], e["about"], e["keywords"]): i for i, e in enumerate(EXAMPLES)}


def _judge_items(ag, lane, about, keywords):
    """Real web search, two judges per result, and a first draft for the best match."""
    q = f"{LANES[lane]} {keywords} {datetime.now().year}"
    profile = {"about": about or "A person looking for opportunities.",
               "keywords": keywords, "must_have": [],
               "avoid": ["pay-to-apply", "already expired"]}
    items = []
    for o in ag.find_tavily(q, 5)[:3]:
        try:
            j = ag.judge(profile, o, [])
        except Exception:  # noqa: BLE001
            continue
        items.append({"title": o["title"], "url": o["url"], "lane": lane, **j,
                      "decision": ag.decide(j)})
    best = max((i for i in items if i["decision"] == "act"), key=lambda i: i["fit"], default=None)
    if best:
        try:
            best["draft"] = ag.draft(profile, {"title": best["title"], "url": best["url"],
                                               "text": best.get("why", "")})
        except Exception:  # noqa: BLE001
            pass
    return items


def _disk(ag):
    return Path(ag.HERE) / "examples_cache.json"


def _save_examples(ag):
    try:
        data = {k: v for k, v in CACHE.items() if k in EXAMPLE_KEYS}
        _disk(ag).write_text(json.dumps(data))
    except OSError:
        pass


def _load_examples(ag):
    try:
        for k, v in json.loads(_disk(ag).read_text()).items():
            if k in EXAMPLE_KEYS and v.get("items"):
                CACHE[k] = v
    except (OSError, ValueError):
        pass


def _fresh(key, ttl=None):
    c = CACHE.get(key)
    ttl = ttl or (EXAMPLE_TTL if key in EXAMPLE_KEYS else CACHE_TTL)
    return c if c and time.time() - c["at"] < ttl else None


def prewarm(ag):
    """Background: keep the three example results fresh so judges get an instant,
    real answer. Runs once at start-up (only for missing/old ones), then daily."""
    _load_examples(ag)
    while True:
        for e in EXAMPLES:
            k = _key(e["lane"], e["about"], e["keywords"])
            c = CACHE.get(k)
            if c and time.time() - c["at"] < REFRESH_AFTER:
                continue
            try:
                items = _judge_items(ag, e["lane"], e["about"], e["keywords"])
                if items:
                    CACHE[k] = {"items": items, "at": time.time()}
                    _save_examples(ag)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(8)
        time.sleep(3600)


def _scan(ag, jid, lane, about, keywords):
    key = _key(lane, about, keywords)
    try:
        items = _judge_items(ag, lane, about, keywords)
        if items:
            CACHE[key] = {"items": items, "at": time.time()}
            if key in EXAMPLE_KEYS:
                _save_examples(ag)
        JOBS[jid] = {"status": "done", "items": items, "ts": time.time()}
    except Exception:  # noqa: BLE001
        stale = CACHE.get(key)
        if stale:  # the live call failed: show the last real result, labelled
            JOBS[jid] = {"status": "done", "items": stale["items"], "ts": time.time(),
                         "cached_at": stale["at"]}
            return
        JOBS[jid] = {"status": "error", "ts": time.time(),
                     "error": "The scan failed. Please try again in a minute."}


def handle_get(h, ag):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)
    if "example" in q:
        try:
            e = EXAMPLES[int(q["example"][0])]
        except (ValueError, IndexError):
            return _json(h, 404, {"status": "error", "error": "No such example."})
        c = CACHE.get(_key(e["lane"], e["about"], e["keywords"]))
        if not c:
            return _json(h, 404, {"status": "error", "error": "Not ready yet."})
        return _json(h, 200, {"status": "done", "items": c["items"], "cached_at": c["at"],
                              "label": e["label"]})
    job = JOBS.get(q.get("job", [""])[0])
    if not job:
        return _json(h, 404, {"status": "error", "error": "Unknown scan."})
    _json(h, 200, job)


def handle_post(h, ag):
    try:
        n = min(int(h.headers.get("Content-Length") or 0), 4000)
        body = json.loads(h.rfile.read(n) or b"{}")
    except ValueError:
        return _json(h, 400, {"error": "Bad request."})
    lane = body.get("lane")
    keywords, about = _clean(body.get("keywords"), 120), _clean(body.get("about"), 300)
    if lane not in LANES or len(keywords) < 3:
        return _json(h, 400, {"error": "Pick a lane and say what you are looking for."})
    hit = _fresh(_key(lane, about, keywords))
    if hit:  # identical to a recent real scan: answer instantly, costs no credits
        jid = uuid.uuid4().hex[:12]
        JOBS[jid] = {"status": "done", "items": hit["items"], "ts": time.time(),
                     "cached_at": hit["at"]}
        return _json(h, 202, {"job": jid})
    ip = (h.headers.get("X-Forwarded-For") or h.client_address[0]).split(",")[0].strip()
    now = time.time()
    per_hour, per_ip = int(ag.env("SCAN_PER_HOUR", "15")), int(ag.env("SCAN_PER_IP", "3"))
    with LOCK:
        for k in [k for k, j in JOBS.items() if now - j["ts"] > 3600]:
            del JOBS[k]
        TIMES[:] = [t for t in TIMES if now - t < 3600]
        mine = [t for t in IP_TIMES.get(ip, []) if now - t < 3600]
        IP_TIMES[ip] = mine
        if len(mine) >= per_ip:
            return _json(h, 429, {"error": "You have used your live scans for this hour. Try again later, or read the sample brief."})
        if len(TIMES) >= per_hour:
            return _json(h, 429, {"error": "Live scans have hit their hourly limit. Try again later."})
        if sum(j["status"] == "running" for j in JOBS.values()) >= 2:
            return _json(h, 503, {"error": "Two scans are already running. Try again in a minute."})
        TIMES.append(now)
        mine.append(now)
        jid = uuid.uuid4().hex[:12]
        JOBS[jid] = {"status": "running", "ts": now}
    threading.Thread(target=_scan, args=(ag, jid, lane, about, keywords), daemon=True).start()
    _json(h, 202, {"job": jid})
