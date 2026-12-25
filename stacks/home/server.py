"""Home: the NAS landing page (:3001).

Serves static/ and a small API, and runs background workers:
  feeds      every 15 min  -> /api/news
  attention  every 30 s    -> /api/attention (+ ntfy push for new urgent incidents)
  arrivals   every 60 s    -> /api/arrivals
  updates    once a day    -> /api/updates
  episodes   every 5 min   -> an alert when a new episode never arrived
  telegram   long polling  -> answers the owner's bot (telegram.py)
State that must survive restarts (incidents, dismissals, acknowledgements) is in DATA/state.json.
The one thing it changes outside its own files: POST /api/apps/<id>/restart restarts that app.
Caddy asks /api/internal/check before letting anyone into another app, so one login covers them all.

/ is the public guest page and /api/public/summary its data. The owner's page (static/admin/) and
every API that isn't explicitly public need the admin login, see auth.py.
"""
import base64
import http.client
import http.cookiejar
import json
import math
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import arrivals
import attention
import backups
import desk
import auth
import discovery
import docker
import episodes
import feeds
import guest
import iptv
import news_db
import passkeys
import report
import settings
import telegram
import updates
import weather

E = os.environ.get
PORT = int(E("PORT", "3001"))
DATA = E("DATA_DIR", "/data")
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
STATE_PATH = os.path.join(DATA, "state.json")
SETTINGS_PATH = os.path.join(DATA, "settings.json")
NEWS_DB = os.path.join(DATA, "news.db")   # archive: every story shown (30 days), opened ones (90 days)
PROM = E("PROM_URL", "http://127.0.0.1:9090")
NETWATCH = E("NETWATCH_URL", "http://127.0.0.1:8790")
ADGUARD = E("ADGUARD_URL", "http://127.0.0.1:8080")   # device names for the desk's LAN list (optional)
ROUTER_DNS = E("ROUTER_DNS", "192.168.1.1")            # the router names its DHCP clients (reverse DNS)
QBT = E("QBT_URL", "http://127.0.0.1:8888")
KUMA = E("KUMA_URL", "http://127.0.0.1:3002")
NTFY_URL = E("NTFY_URL", "")
MARKS = E("BACKUP_MARKS", "/backup-marks")   # see backups.py
BACKUP_MARKS = {"iphone": E("IPHONE_MARK", "/iphone-last-success"), "pc": f"{MARKS}/pc",
                "documents": f"{MARKS}/documents", "disks": f"{MARKS}/disks"}
UPDATES_PATH = os.path.join(DATA, "updates.json")
UPDATES_EVERY = 24 * 3600
EPISODES_DB = E("EPISODES_DB", "/autobangumi/data.db")   # AutoBangumi's own, only read
TRIP = E("TRIP_FILE", "/quando-esco/next.json")          # when to leave home, kept by the bot quando-esco, only read
EPISODES_PATH = os.path.join(DATA, "episodes.json")
TELEGRAM_PATH = os.path.join(DATA, "telegram.json")
UA = {"User-Agent": "nas-home/1.0 (personal feed reader)"}

ADMIN_STATIC = os.path.join(STATIC, "admin")
LOGIN_BODY_LIMIT = 4096
SETTINGS_BODY_LIMIT = 65536
IPTV_BODY_LIMIT = 6_000_000      # a playlist file, as JSON text
FEED_NAME_LIMIT = 80
PASSKEY_BODY_LIMIT = 16384      # above the 4 KB clientDataJSON cap plus base64url overhead
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "3443"))


def http_exempt(path):
    """Plain-HTTP exceptions for GET and HEAD (TV and playlist clients can't do our HTTPS); path includes the query.
    A path with .. (or an encoded dot) is never exempt, so /tv/../admin/ can't use the TV exception."""
    p, _, qs = path.partition("?")
    if ".." in p or "%2e" in p.lower():
        return False
    if p in ("/tv", "/api/public/tv", "/iptv.m3u") or p.startswith("/tv/"):
        return True
    return p == "/api/news" and "opened" not in urllib.parse.parse_qs(qs).get("topic", [])
SHOW_LISTS = {"rail_nas": lambda s: s["rail"]["nas"], "rail_services": lambda s: s["rail"]["services"], "cards": lambda s: s["cards"]}
FEEDS_WAKE = threading.Event()   # set to refresh the news now instead of at the next 15-minute cycle
THROTTLE = auth.Throttle()
CHALLENGES = passkeys.Challenges()
PASSKEYS = passkeys.Store(passkeys.default_path())   # one Store: it locks per instance
login_lock = threading.Lock()   # one password check at a time: scrypt is deliberately expensive
lock = threading.Lock()
os.makedirs(DATA, exist_ok=True)
STORE = settings.Store(SETTINGS_PATH, os.path.join(HERE, "feeds.json"))
STATE = {}
LATEST = {"attention": {"items": [], "urgent": None, "sources_down": []}, "news": [], "news_errors": [],
          "news_updated": 0, "arrivals": {"arrived": [], "downloading": []}, "inputs": None, "inputs_at": 0, "weather": None,
          "updates": {"items": [], "checked": 0}, "episodes": None,
          "iptv": {"lists": [], "playlist": "", "counts": None, "checked": 0, "checking": False}}


def alert_rules():
    """The stored alert numbers and phone switch."""
    return STORE.get()["alerts"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------- state file ----------
def load_state():
    try:
        with open(STATE_PATH) as f:
            saved = json.load(f)
        if not isinstance(saved, dict):
            raise ValueError("not an object")
        STATE.update(saved)
    except OSError:
        pass   # first start
    except ValueError as e:
        log("state.json is unreadable, starting empty (kept as state.json.bad):", e)
        os.replace(STATE_PATH, STATE_PATH + ".bad")


def save_state():
    os.makedirs(DATA, exist_ok=True)
    tmp = STATE_PATH + ".part"
    with open(tmp, "w") as f:
        json.dump(STATE, f)
        f.flush()
        os.fsync(f.fileno())   # or a power cut could leave an empty file behind the new name
    os.replace(tmp, STATE_PATH)


# ---------- inputs ----------
def get(url, headers=None, timeout=10, opener=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with (opener.open(req, timeout=timeout) if opener else urllib.request.urlopen(req, timeout=timeout)) as r:
        return r.read()


FEED_LIMIT = 5_000_000   # bytes: a feed bigger than this is junk
FEED_DEADLINE = 10       # seconds for the whole download, not per read (a trickling server can't stall us)


def _download(url, limit, deadline):
    start, chunks, size = time.monotonic(), [], 0
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=min(deadline, 10)) as r:
        while True:
            if time.monotonic() - start > deadline:
                raise TimeoutError(f"{url}: slower than {deadline} s")
            chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
            if not chunk:
                return b"".join(chunks)
            size += len(chunk)
            if size > limit:
                raise ValueError(f"{url}: larger than {limit} bytes")
            chunks.append(chunk)


def get_limited(url, limit=FEED_LIMIT, deadline=FEED_DEADLINE):
    """The whole fetch within the deadline (see _within)."""
    return _within(deadline, lambda: _download(url, limit, deadline))


def prom_vector(query):
    d = json.loads(get(PROM + "/api/v1/query?" + urllib.parse.urlencode({"query": query})))
    return d["data"]["result"]


def prom_one(query):
    r = prom_vector(query)
    return float(r[0]["value"][1]) if r else None


def prom_by(query, label):
    return {x["metric"].get(label, ""): float(x["value"][1]) for x in prom_vector(query)}


_median = {"value": None, "at": 0}


def speed_median(now, every=3600):
    """The usual internet speed. A month of readings is a heavy question and the answer hardly moves: ask once an hour."""
    if now - _median["at"] > every or _median["value"] is None:
        _median.update(value=prom_one("quantile_over_time(0.5, mc_speedtest_download_bits_per_second[30d])"), at=now)
    return _median["value"]


def app_name(container):
    """The name the owner knows a container by."""
    return next((x["name"] for x in STORE.get()["services"] if x["container"] == container), container)


def read_mem_top():
    """(name, bytes, container) of the app using the most memory, or None."""
    r = prom_vector("topk(1, mc_container_memory_bytes)")
    return (app_name(r[0]["metric"]["name"]), float(r[0]["value"][1]), r[0]["metric"]["name"]) if r else None


RAID = E("RAID_STATE", "/sys/block/md1/md")   # what the monthly check found (scripts/nas-check.sh)
RAID_WORK = ("check", "repair", "resync", "recover", "reshape")
SLOWDOWN = 0.55   # a hard disk reads its end at 45% of the speed of its start: measured on these two, 24 Dec 2026


def read_raid(name):
    with open(os.path.join(RAID, name)) as f:
        return f.read().strip()


def raid_differs():
    """Sectors that aren't the same on both disks. None while they are being compared, or if that can't be read."""
    try:
        return int(read_raid("mismatch_cnt")) if read_raid("sync_action") == "idle" and read_raid("last_sync_action") == "check" else None
    except (OSError, ValueError):
        return None


RAID_SEEN = {}   # the first reading of the job that runs now: {"work", "at", "done"}


def raid_work(now):
    """What keeps the disks busy for hours: {"work", "done": 0 to 1, "ends": time or None}. None if nothing does."""
    try:
        work = read_raid("sync_action")
        done, total = (int(x) for x in read_raid("sync_completed").split("/"))   # sectors of 512 bytes
        done /= total
    except (OSError, ValueError, ZeroDivisionError):
        work = None
    if work not in RAID_WORK:
        RAID_SEEN.clear()
        return None
    if RAID_SEEN.get("work") != work or done < RAID_SEEN["done"]:
        RAID_SEEN.update(work=work, at=now, done=done)

    def way(a, b):
        """How long from a to b, in units: the speed falls in a straight line, so this is the area under 1/speed."""
        return math.log((1 - SLOWDOWN * a) / (1 - SLOWDOWN * b))
    try:
        took = now - RAID_SEEN["at"]
        if took >= 1800 and done > RAID_SEEN["done"]:   # measured on all the time seen: a short slowdown changes little
            unit = took / way(RAID_SEEN["done"], done)
        else:   # KB/s now -> sectors/s
            unit = total * (1 - SLOWDOWN * done) / (int(read_raid("sync_speed")) * 2 * SLOWDOWN)
        ends = now + unit * way(done, 1)
    except (OSError, ValueError, ZeroDivisionError):
        ends = None
    return {"work": work, "done": done, "ends": ends}


def read_prom():
    return {
        "md_active": prom_one('node_md_disks{device="md1",state="active"}'),
        "md_required": prom_one('node_md_disks_required{device="md1"}'),
        "smart_status": prom_by("smartctl_device_smart_status", "device"),
        "disk_errors": prom_one("sum(node_btrfs_device_errors_total)"),
        "raid_differs": raid_differs(),
        "raid_work": raid_work(time.time()),
        "drive_temp": prom_by('smartctl_device_temperature{temperature_type="current"}', "device"),
        "free_ratio": prom_one('node_filesystem_avail_bytes{mountpoint="/volume1"} / node_filesystem_size_bytes{mountpoint="/volume1"}'),
        "free_bytes": prom_one('node_filesystem_avail_bytes{mountpoint="/volume1"}'),
        # kept for a day: a restart of the collector is not a change of speed
        "speed_last": prom_one("last_over_time(mc_speedtest_download_bits_per_second[1d])"),
        "speed_median": speed_median(time.time()),
        "mem_free_pct": prom_one("100 * node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes"),
        "mem_top": read_mem_top(),
    }


def next_trip():
    """For the desk display. The bot may never have written it: then there is nothing to show."""
    try:
        with open(TRIP, encoding="utf-8") as f:
            return desk.trip(f.read(4096), time.time())
    except (OSError, UnicodeDecodeError):
        return None


# ---- Desk details (GET /api/desk/details): read only while a detail screen is shown ----

DETAILS_TTL = 15   # seconds: two quick swipes don't query twice
ARP = "/proc/net/arp"   # host networking: the NAS's own neighbour table


def read_live():
    return {"ping": prom_one("mc_speedtest_ping_ms"),
            "rx": prom_one('rate(node_network_receive_bytes_total{device="eth0"}[1m]) * 8'),
            "tx": prom_one('rate(node_network_transmit_bytes_total{device="eth0"}[1m]) * 8')}


def read_tailscale():
    return desk.tailscale(prom_by("mc_tailscale_peer_online", "name"), prom_by("mc_tailscale_peer_last_seen_seconds", "name"))


def read_adguard_clients():
    user = E("ADGUARD_USER", "")
    if not user:
        return None
    auth_header = "Basic " + base64.b64encode(f"{user}:{E('ADGUARD_PASS', '')}".encode()).decode()
    return json.loads(get(ADGUARD + "/control/clients", {"Authorization": auth_header}))


PTR_TTL = 600   # seconds: router names rarely change


def read_router_names(ips, dns=None, wait=1.5):
    """Reverse DNS for each IP straight from the router (AdGuard doesn't forward private PTR lookups).
    All questions go out at once; answers are collected for at most `wait` seconds. Cached 10 min."""
    now = time.time()
    cache = LATEST.setdefault("ptr", {})   # ip -> (name or None, when)
    todo = [ip for ip in ips if ip not in cache or now - cache[ip][1] > PTR_TTL]
    if todo:
        ids = {i + 1: ip for i, ip in enumerate(todo)}
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for qid, ip in ids.items():
                s.sendto(desk.ptr_query(ip, qid), dns or (ROUTER_DNS, 53))
            deadline, got = now + wait, {}
            while len(got) < len(ids) and time.time() < deadline:
                s.settimeout(max(0.01, deadline - time.time()))
                try:
                    qid, name = desk.ptr_answer(s.recv(512))
                except OSError:
                    break
                if qid in ids:
                    got[ids[qid]] = name
        for ip in todo:
            cache[ip] = (got.get(ip), now)
    return {ip: cache[ip][0] for ip in ips if ip in cache and cache[ip][0]}


def read_lan():
    with open(ARP) as f:
        arp = f.read()
    try:
        clients = read_adguard_clients()
    except (OSError, ValueError):
        clients = None   # AdGuard down or refusing: the list still shows, with router names or IPs
    ips = [d["ip"] for d in desk.lan(arp, None)]
    try:
        ptr = read_router_names(ips)
    except OSError:
        ptr = None
    return desk.lan(arp, clients, ptr)


def read_details():
    now = time.time()
    with lock:
        cached = LATEST.get("details")
        if cached and now - cached[0] < DETAILS_TTL:
            return cached[1]
        prom = (LATEST["inputs"] or {}).get("prom")
        att = LATEST["attention"]
        netwatch = (None if "netwatch" in att.get("sources_down", []) else
                    sum(1 for i in att["items"] if i.get("app") == "netwatch" and not i.get("resolved")))
        wd = weather.fresh(LATEST.get("weather_details"), now)

    def safe(read):
        try:
            return read()
        except Exception as e:   # one dead source must not blank the others
            print(f"desk details: {read.__name__}: {e}", flush=True)
            return None

    live, ts, lan = safe(read_live), safe(read_tailscale), safe(read_lan)
    w = {k: v for k, v in wd.items() if k != "fetched"} if wd else None
    data = desk.details(w, desk.storage(prom), desk.network(prom, live, netwatch), ts, lan, now)
    with lock:
        LATEST["details"] = (now, data)
    return data


def read_kuma():
    key = E("KUMA_API_KEY", "")
    if not key:
        return None   # not configured: rule skipped, reported in sources_down
    auth = base64.b64encode(f":{key}".encode()).decode()
    out = {}
    for line in get(KUMA + "/metrics", {"Authorization": "Basic " + auth}).decode().splitlines():
        if line.startswith("monitor_status{"):
            labels, value = line.rsplit(" ", 1)
            name = labels.split('monitor_name="', 1)[1].split('"', 1)[0]
            out[name] = int(float(value))   # 1 up, 0 down, 2 pending, 3 maintenance
    return out


_restart_samples = {}   # container -> [(t, RestartCount)]
_LONG_UP = re.compile(r"^Up (?:1[1-9]|[2-5]\d) minutes|^Up (?:About an hour|\d+ (?:hours|days|weeks|months|years))")


def read_containers():
    return docker.containers()


def read_restarts(now, containers):
    """{container: restarts in the last 10 minutes}. Only asks Docker again about the ones that started recently."""
    if containers is None:
        raise OSError("docker proxy unavailable")
    out = {}
    for c in containers:
        name, hist = c["Names"][0].lstrip("/"), _restart_samples.get(c["Id"], [])
        if hist and _LONG_UP.match(c.get("Status", "")):
            count = hist[-1][1]
        else:
            count = docker.container(c["Id"]).get("RestartCount", 0)
        hist = [x for x in hist if now - x[0] <= 600] + [(now, count)]
        _restart_samples[c["Id"]] = hist
        out[name] = count - hist[0][1]
    for gone in _restart_samples.keys() - {c["Id"] for c in containers}:
        del _restart_samples[gone]
    return out


class Qbt:
    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = [("Referer", QBT)]

    def torrents(self):
        try:
            return json.loads(get(QBT + "/api/v2/torrents/info", opener=self.op))
        except urllib.error.HTTPError as e:
            if e.code != 403:
                raise
            body = urllib.parse.urlencode({"username": E("QBT_USER", ""), "password": E("QBT_PASS", "")}).encode()
            self.op.open(QBT + "/api/v2/auth/login", body, timeout=10)
            return json.loads(get(QBT + "/api/v2/torrents/info", opener=self.op))


qbt = Qbt()


def send_push(title, detail):
    if not NTFY_URL:
        return
    req = urllib.request.Request(NTFY_URL, data=detail.encode(), method="POST",
                                 headers={"Title": f"URGENT: {title}", "Priority": "urgent", "Tags": "rotating_light"})
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except OSError as e:
        log("push failed:", e)


def send_note(title, detail):
    """A normal-priority ntfy message (desk display reminders), unlike the URGENT attention pushes."""
    if not NTFY_URL:
        return
    req = urllib.request.Request(NTFY_URL, data=detail.encode(), method="POST",
                                 headers={"Title": title, "Priority": "default", "Tags": "battery"})
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except OSError as e:
        log("note failed:", e)


def local_now():
    return datetime.now()   # the container runs in Europe/Rome, like the weather window


DESK_NOTE = "Schermo della scrivania"


# ---------- workers ----------
def gather_inputs(now):
    inputs, down = {"containers": None, "broken": None, "stuck": None, "episodes": LATEST["episodes"],
                    "backups": backups.read(BACKUP_MARKS)}, []
    if now - LATEST["arrivals"].get("updated", 0) < ARRIVALS_STALE:
        inputs["stuck"] = LATEST["arrivals"]["downloading"]
    try:
        inputs["containers"] = read_containers()
    except Exception as e:  # noqa: BLE001 - same as the sources below
        log("containers unavailable:", e)
    if inputs["containers"] is not None:
        ignored = {s["container"] for s in STORE.get()["services"] if s["state"] == "ignored"}
        inputs["broken"] = [{"container": c, "name": app_name(c), "why": why} for c, why in discovery.not_working(inputs["containers"], ignored)]
    for key, read in (("netwatch", lambda: json.loads(get(NETWATCH + "/api/state"))), ("kuma", read_kuma),
                      ("prom", read_prom), ("restarts", lambda: read_restarts(now, inputs["containers"]))):
        try:
            inputs[key] = read()
        except Exception as e:  # noqa: BLE001 - a source being down must not stop the others
            inputs[key] = None
            log(key, "unavailable:", e)
        if inputs[key] is None:
            down.append(key)
    return inputs, down


def scan_containers(containers):
    try:
        STORE.update(lambda s: discovery.apply(s, containers))
    except Exception as e:  # noqa: BLE001 - disk full, nonsense from Docker: alerts matter more, just log it
        log("container scan failed:", e)


def attention_tick(gather=gather_inputs):
    now = time.time()
    inputs, down = gather(now)
    scan_containers(inputs.get("containers"))
    rules = alert_rules()
    with lock:
        items, urgent, pushes = attention.evaluate(inputs, STATE, now, rules)
        LATEST["attention"] = {"items": items, "urgent": urgent, "sources_down": down}
        LATEST["inputs"], LATEST["inputs_at"] = inputs, now   # raw readings for the guest status line
        try:
            save_state()
        except OSError as e:   # e.g. disk full: keep showing and pushing, just log it
            log("state not saved:", e)
    if rules["push"]:   # while off, a problem counts as already pushed: nothing is sent later
        for p in pushes:
            send_push(p["title"], p["detail"])
    with lock:
        held = desk.due(STATE.setdefault("desk", {}), local_now())
    if rules["push"]:
        for title in held:
            send_note(title, DESK_NOTE)


def feeds_tick():
    cfg = [f for f in STORE.get()["feeds"] if f["enabled"]]
    items, errors = feeds.fetch_all(cfg, get_limited)
    cutoff = time.time() - 3 * 86400
    LATEST["news"] = feeds.balance(feeds.dedupe([i for i in items if i["published"] > cutoff]))[:60]
    LATEST["news_errors"], LATEST["news_updated"] = errors, time.time()
    news_db.store(NEWS_DB, LATEST["news"], time.time())
    news_db.prune(NEWS_DB, time.time())
    if errors:
        log("feeds failed:", ", ".join(errors))


ARRIVALS_STALE = 600   # seconds without an answer from qBittorrent


def arrivals_tick():
    LATEST["arrivals"] = {**arrivals.build(qbt.torrents(), time.time()), "updated": time.time()}


def write_json(path, data):
    with open(path + ".part", "w") as f:
        json.dump(data, f)
    os.replace(path + ".part", path)


EPISODES_FEEDS_EVERY = 3600   # the feeds belong to someone else's site; AutoBangumi's own list costs nothing
_episodes_read = {"at": 0}


def episodes_tick():
    LATEST["episodes"] = None   # until this look succeeds, nothing is claimed
    now = time.time()
    try:
        with open(EPISODES_PATH) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    due = now - _episodes_read["at"] >= EPISODES_FEEDS_EVERY
    found = episodes.check(episodes.read(EPISODES_DB), get_limited if due else None, state, now, log)
    write_json(EPISODES_PATH, state)
    LATEST["episodes"] = found
    if due:
        _episodes_read["at"] = now


def update_rows(containers):
    """What updates.check needs to know about each running container."""
    rows = []
    for c in containers:
        name = c["Names"][0].lstrip("/")
        if c.get("State") != "running":
            continue
        ref = c["Image"]
        if ref.startswith("sha256:"):   # its tag has moved to a newer download: Docker shows the id, its settings the name
            ref = docker.container(c["Id"])["Config"]["Image"]
        rows.append({"container": name, "stack": (c.get("Labels") or {}).get("com.docker.compose.project", ""),
                     "ref": ref, "image": c["ImageID"], "digests": docker.image(c["ImageID"]).get("RepoDigests") or []})
    return rows


def updates_tick():
    """Once a day. Kept in a file, so restarting Home doesn't ask the registries again."""
    if time.time() - LATEST["updates"]["checked"] < UPDATES_EVERY:
        return
    LATEST["updates"] = {"items": updates.check(update_rows(read_containers()), log=log), "checked": time.time()}
    write_json(UPDATES_PATH, LATEST["updates"])


def load_updates():
    try:
        with open(UPDATES_PATH) as f:
            saved = json.load(f)
        LATEST["updates"] = {"items": list(saved["items"]), "checked": float(saved["checked"])}
    except (OSError, ValueError, KeyError, TypeError):
        pass   # first start: asked for soon


def updates_view():
    """What is still to update: an app that runs another image than at the last check has been updated since."""
    data = LATEST["updates"]
    try:
        now_running = {c["Names"][0].lstrip("/"): c["ImageID"] for c in LATEST["inputs"]["containers"]}
    except (TypeError, KeyError, IndexError, AttributeError):
        now_running = None   # Docker can't be read right now: show the last check as it was
    items = [u for u in data["items"] if now_running is None or now_running.get(u["container"]) == u["image"]]
    def called(u):   # Home's name for the app, or what the image is called (Prometheus, Caddy…)
        name = app_name(u["container"])
        return name if name != u["container"] else u.get("name") or name
    return {"checked": data["checked"], "items": [{"name": called(u), **{k: u[k] for k in ("stack", "current", "latest")}} for u in items]}


IPTV_SEED = [u for u in E("IPTV_LISTS", "").split(",") if u]   # only used once, to fill the managed lists
IPTV_PATH = os.path.join(DATA, "iptv.json")
IPTV_FILES = os.path.join(DATA, "iptv-files")
IPTV_CATALOG_PATH = os.path.join(DATA, "iptv-catalog.json")
IPTV_CATALOG = "https://iptv-org.github.io/api/"       # language and category of every channel
IPTV_CATALOG_LIMIT = 40_000_000
IPTV_KNOWN = {}                  # the last catalog that could be read; empty means nothing can be judged yet
IPTV_EVERY = 6 * 3600
IPTV_RETRY = 1800                # after a list couldn't be read: sooner than the next regular check
IPTV_MAX_LISTS = 20
IPTV_LOCK = threading.Lock()
IPTV_WAKE = threading.Event()
IPTV_WANT = set()                # list ids to check now; "all" for every one


def _resolve(host):
    return {a[4][0] for a in socket.getaddrinfo(host, None)}


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not iptv.is_public(newurl, _resolve):
            raise urllib.error.URLError("redirect to a private address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


IPTV_OPENER = urllib.request.OpenerDirector()   # no file: or ftp: handlers, unlike urlopen's default
for _handler in (urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(),
                 urllib.request.HTTPErrorProcessor(), _PublicRedirects()):
    IPTV_OPENER.add_handler(_handler)


def _within(deadline, work):
    """work() within the deadline. In a thread because redirects, slow headers and DNS happen inside urlopen,
    out of reach of any check between reads. A late thread ends with its socket timeout."""
    box = {}

    def run():
        try:
            box["data"] = work()
        except Exception as e:  # noqa: BLE001 - handed to the caller below
            box["error"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(deadline)
    if t.is_alive():
        raise TimeoutError(f"slower than {deadline} s")
    if "error" in box:
        raise box["error"]
    return box["data"]


def iptv_fetch(url, limit, timeout, keep=None, headers=None):
    """For iptv.probe: public addresses only. Reads up to `limit` bytes but holds on to the first `keep`."""
    if not iptv.is_public(url, _resolve):
        raise ValueError("not a public address")

    def work():
        start, chunks, size, held = time.monotonic(), [], 0, 0
        all_headers = {"User-Agent": "VLC/3.0.20 LibVLC/3.0.20", **(headers or {})}
        req = urllib.request.Request(urllib.parse.quote(url, safe=":/?&=%#+,;@~-_.!*()[]"), headers=all_headers)
        with IPTV_OPENER.open(req, timeout=min(timeout, 10)) as r:
            final = r.geturl()
            while size < limit:
                if time.monotonic() - start > timeout:
                    raise TimeoutError(url)
                chunk = r.read1(65536)
                if not chunk:
                    break
                size += len(chunk)
                if keep is None or held < keep:
                    chunks.append(chunk)
                    held += len(chunk)
        data = b"".join(chunks)
        return (data[:keep] if keep else data), time.monotonic() - start, final
    return _within(timeout, work)


def iptv_file(list_id):
    return os.path.join(IPTV_FILES, list_id + ".m3u")


def iptv_read(lst):
    if lst["kind"] == "file":
        with open(iptv_file(lst["id"]), encoding="utf-8", errors="replace") as f:
            return f.read()
    return iptv_fetch(lst["url"], iptv.FILE_LIMIT, 30)[0].decode("utf-8", "replace")


def _iptv_rows(lists):
    return [r for lst in lists for r in lst["rows"]]


def _iptv_head(lists):
    return next((lst["head"] for lst in lists if lst.get("head")), "")


def iptv_save():
    """Caller holds IPTV_LOCK."""
    tmp = IPTV_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in LATEST["iptv"].items() if k != "checking"}, f)
    os.replace(tmp, IPTV_PATH)


def iptv_refresh_catalog():
    """Keeps the last good catalog when iptv-org can't be reached."""
    global IPTV_KNOWN
    try:
        feeds, channels = (json.loads(iptv_fetch(IPTV_CATALOG + name, IPTV_CATALOG_LIMIT, 120)[0]) for name in ("feeds.json", "channels.json"))
        known = iptv.catalog(feeds, channels)
        tmp = IPTV_CATALOG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(known, f)
        os.replace(tmp, IPTV_CATALOG_PATH)
        IPTV_KNOWN = known
    except Exception as e:  # noqa: BLE001 - a missing catalog must not stop the check
        log("iptv catalog not updated:", e)


def _iptv_allowed(rows):
    """Without a catalog nothing is allowed: an unfiltered playlist must never be published."""
    return iptv.curate(rows, IPTV_KNOWN) if IPTV_KNOWN else []


def iptv_run(only=None, now=None):
    """Checks every list, or just the ids in `only`. Reading and probing happen outside the lock."""
    now = now or time.time()
    with IPTV_LOCK:
        targets = [lst for lst in LATEST["iptv"]["lists"] if only is None or lst["id"] in only]
        LATEST["iptv"]["checking"] = bool(targets)
    if not targets:
        return
    try:
        iptv_refresh_catalog()
        fresh, complete = iptv.check_lists(targets, iptv_read, iptv_fetch, now)
    except Exception:
        with IPTV_LOCK:
            LATEST["iptv"]["checking"] = False
        raise
    done = {lst["id"]: lst for lst in fresh}
    with IPTV_LOCK:
        cur = LATEST["iptv"]
        cur["lists"] = [done.get(lst["id"], lst) for lst in cur["lists"]]   # a list deleted meanwhile stays deleted
        rows = _iptv_rows(cur["lists"])
        allowed = _iptv_allowed(rows)
        if iptv.usable(allowed):
            cur["playlist"] = iptv.clean(allowed, _iptv_head(cur["lists"]))
        cur["counts"] = iptv.counts(rows)
        if only is None:
            cur["checked"] = now if complete else now - IPTV_EVERY + IPTV_RETRY
        cur["checking"] = False
        iptv_save()


def iptv_loop():
    """Regular checks, plus the ones asked for from the page."""
    while True:
        IPTV_WAKE.wait(300)
        IPTV_WAKE.clear()
        with IPTV_LOCK:
            want = set(IPTV_WANT)
            IPTV_WANT.clear()
            due = time.time() - LATEST["iptv"]["checked"] >= IPTV_EVERY
        try:
            if due or "all" in want:
                iptv_run()
            elif want:
                iptv_run(want)
        except Exception as e:  # noqa: BLE001 - keep the worker alive
            log("iptv check failed:", e)


def iptv_ask(what):
    with IPTV_LOCK:
        IPTV_WANT.add(what)
    IPTV_WAKE.set()


def load_iptv():
    """Saved state, or the first lists from IPTV_LISTS. An older file had no lists: it keeps its playlist until a new check."""
    try:
        with open(IPTV_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    managed = "lists" in data
    global IPTV_KNOWN
    try:
        with open(IPTV_CATALOG_PATH, encoding="utf-8") as f:
            IPTV_KNOWN = json.load(f)
    except (OSError, ValueError):
        IPTV_KNOWN = {}
    filtered = iptv.CHINESE in data.get("playlist", "")     # a playlist from before the filter is rebuilt right away
    lists = data["lists"] if managed else [iptv.new_list("url", "", u) for u in IPTV_SEED]
    LATEST["iptv"] = {"lists": lists, "playlist": data.get("playlist", ""), "counts": data.get("counts"),
                      "checked": data.get("checked", 0) if managed and filtered else 0, "checking": False}
    os.makedirs(IPTV_FILES, exist_ok=True)
    if lists and not managed:
        with IPTV_LOCK:
            iptv_save()


def iptv_status():
    with IPTV_LOCK:
        cur = LATEST["iptv"]
        rows = _iptv_rows(cur["lists"])
        return {"counts": iptv.counts(rows) if rows else cur["counts"], "checked": cur["checked"], "checking": cur["checking"],
                "lists": [iptv.view(lst) for lst in cur["lists"]]}


def iptv_add(lst):
    """Adds a list and asks for it to be checked; False when there are already too many."""
    with IPTV_LOCK:
        if len(LATEST["iptv"]["lists"]) >= IPTV_MAX_LISTS:
            return False
        LATEST["iptv"]["lists"].append(lst)
        iptv_save()
    iptv_ask(lst["id"])
    return True


def iptv_delete(list_id):
    with IPTV_LOCK:
        cur = LATEST["iptv"]
        left = [lst for lst in cur["lists"] if lst["id"] != list_id]
        if len(left) == len(cur["lists"]):
            return False
        cur["lists"] = left
        rows = _iptv_rows(left)
        allowed = _iptv_allowed(rows)
        cur["playlist"] = iptv.clean(allowed, _iptv_head(left)) if iptv.counts(allowed)["online"] else ""
        cur["counts"] = iptv.counts(rows)
        iptv_save()
    try:
        os.remove(iptv_file(list_id))
    except OSError:
        pass   # a list from an address has no file
    return True


def weather_tick():
    # A failed fetch raises here, so the previous weather stays until weather.fresh() retires it
    raw, now = json.loads(get_limited(weather.URL)), datetime.now()
    LATEST["weather"] = weather.build(raw, now, time.time())
    LATEST["weather_details"] = {**weather.details(raw, now), "fetched": time.time()}   # the desk's weather screen


# ---------- the Telegram bot: what it can say and do (texts in report.py) ----------
def restartable_apps():
    """[(id, name)]. Never Home: the bot lives in it."""
    return [(s["id"], s["name"]) for s in STORE.get()["services"] if s["container"] and s["id"] != "home" and s["state"] == "known"]


def restart_container(row):
    """True if Docker did it."""
    log("restarting", row["container"], "as asked")
    try:
        docker.restart(row["container"])
    except (OSError, ValueError) as e:
        log("restart failed:", e)
        return False
    return True


def say_restart(sid):
    row = next(x for x in STORE.get()["services"] if x["id"] == sid)
    return f"{row['name']} was restarted." if restart_container(row) else f"{row['name']} couldn't be restarted. Try from Dockge."


def pending_updates():
    return len({u["stack"] or u["name"] for u in updates_view()["items"]})


def say_status():
    cpu = prom_one('100 * (1 - avg(rate(node_cpu_seconds_total{mode="idle"}[2m])))')
    return report.status(LATEST["attention"], (LATEST["inputs"] or {}).get("prom"), cpu, pending_updates(), time.time())


def say_services():
    inputs = LATEST["inputs"] or {}
    if inputs.get("containers") is None:
        raise OSError("docker proxy unavailable")
    rows = [(s["name"], s["container"], s["running"]) for s in STORE.get()["services"] if s["container"] and s["state"] == "known"]
    return report.services(rows, {b["container"]: b["why"] for b in inputs["broken"] or []},
                           [name for name, up in (inputs.get("kuma") or {}).items() if up == 0])


def say_speed():
    day = lambda name: prom_one(f"last_over_time(mc_speedtest_{name}[1d])")  # noqa: E731
    now = time.time()
    return report.speed(day("download_bits_per_second"), day("upload_bits_per_second"), day("ping_ms"), speed_median(now),
                        day("last_timestamp_seconds"), now)


def say_net():
    return report.net(json.loads(get(NETWATCH + "/api/state"))["summary"])


def say_dns():
    top = prom_vector("mc_adguard_top_blocked")
    return report.dns(prom_one("mc_adguard_queries_24h"), prom_one("mc_adguard_blocked_24h"), prom_one("mc_adguard_latency_seconds"),
                      top[0]["metric"].get("domain") if top else None)


def say_torrents():
    return report.torrents(LATEST["arrivals"], time.time())


def say_backups():
    now = time.time()
    return report.backups(backups.view(backups.read(BACKUP_MARKS), now), now)


def say_morning():
    now = time.time()
    return report.morning(LATEST["attention"], LATEST["arrivals"], weather.fresh(LATEST["weather"], now), now, (LATEST["inputs"] or {}).get("prom"))


BOT = telegram.Bot(TELEGRAM_PATH, {
    "status": ("Status", say_status), "services": ("Apps", say_services), "torrents": ("Downloads", say_torrents),
    "speed": ("Internet speed", say_speed), "dns": ("Ad blocking", say_dns), "net": ("Connections", say_net),
    "backups": ("Backups", say_backups)}, restartable_apps, say_restart, say_morning, log=log)


def feeds_loop():
    while True:
        FEEDS_WAKE.clear()   # before fetching: a change made during the fetch runs it again
        try:
            feeds_tick()
        except Exception as e:  # noqa: BLE001 - keep the worker alive
            log("feeds_tick failed:", e)
        FEEDS_WAKE.wait(900)


def loop(fn, every):
    while True:
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - keep the worker alive
            log(fn.__name__, "failed:", e)
        time.sleep(every)


# ---------- HTTP ----------
def _app_view(x):
    return {**{k: x[k] for k in ("id", "name", "icon", "mono", "port", "scheme")}, "about": settings.ABOUT.get(x["id"], "")}


def layout_view():
    """What the pages need to draw docks, rails and cards. Mission Control gets this without a login: keep it minimal."""
    s = STORE.get()
    return {"dock": [_app_view(x) for x in s["services"] if x["on_dock"]],
            "rail": s["rail"], "cards": s["cards"], "push": s["alerts"]["push"]}


def other_apps():
    """Your apps that aren't in the dock, for the search on Home. One without a port has no page to open."""
    return [_app_view(x) for x in STORE.get()["services"] if x["state"] == "known" and not x["on_dock"]]


def prom_target(path, qs):
    return f"{PROM}/api/v1/query?{qs}" if path == "/api/prom/query" else None


DEMO = {"id": "demo", "level": "urgent", "title": "Possible intrusion",
        "detail": "203.0.113.7 (Amsterdam, NL) · SSH · On blocklist.de (demo, nothing was sent)",
        "app": "netwatch", "since": 0, "resolved": False, "acked": False}
DEMO_MANY = [  # ?demo=many: preview several cards in priority order (never stored, never pushed)
    {**DEMO, "id": "demo-1", "since": time.time() - 200},
    {"id": "demo-2", "level": "urgent", "title": "AdGuard is down", "detail": "It stopped answering. A restart usually fixes it. (demo)",
     "app": "dockge", "since": time.time() - 900, "resolved": False, "acked": True},
    {"id": "demo-3", "level": "normal", "title": "Free space low", "detail": "12% left. Delete files you no longer need. (demo)",
     "app": "ugos", "since": time.time() - 7200, "resolved": False, "acked": False},
    {"id": "demo-4", "level": "normal", "title": "Slow internet", "detail": "310 Mb/s in the last test, usually 930. Test again to be sure. (demo)",
     "app": "speedtest", "since": time.time() - 3 * 3600, "resolved": True, "acked": False},
]


def _edit_service(s, sid, **changes):
    next(x for x in s["services"] if x["id"] == sid).update(changes)


def _in_order(rows, ids):
    """rows rearranged to follow ids, which must name each row exactly once."""
    by_id = {x["id"]: x for x in rows}
    if sorted(ids) != sorted(by_id):
        raise ValueError("the list changed, reload the page")
    return [by_id[i] for i in ids]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC, **kw)

    def json(self, obj, code=200, cookie=None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def client_addr(self):
        """Who is asking, for the throttle. Behind Caddy every connection is 127.0.0.1, so use the client
        address Caddy appended (the last X-Forwarded-For entry; earlier ones could be sent by the client)."""
        if auth.via_proxy(self):
            last = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            if last:
                return last
        return self.client_address[0]

    def logged_in(self):
        return auth.session_ok(self.headers.get("Cookie"), time.time())

    def desk_denied(self):
        """The desk display's bearer token: 404 while DESK_TOKEN is unset, 401 when wrong. True = answered."""
        token = E("DESK_TOKEN", "")
        if not token:
            self.close_connection = True   # a POST body stays unread
            self.send_error(404)
            return True
        if not desk.token_ok(self.headers.get("Authorization"), token):
            self.close_connection = True
            self.json({"error": "token"}, 401)
            return True
        return False

    def desk_battery(self):
        if self.desk_denied():
            return None
        body = self.read_json(1024)
        if body is None:
            return None
        level, charging = body.get("level"), body.get("charging")
        if type(level) is not int or not 0 <= level <= 100 or type(charging) is not bool:
            return self.json({"error": "bad request"}, 400)
        with lock:
            titles = desk.battery(STATE.setdefault("desk", {}), level, charging, local_now())
            try:
                save_state()
            except OSError as e:
                log("state not saved:", e)
        if alert_rules()["push"]:
            for title in titles:
                send_note(title, DESK_NOTE)
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return None

    def check_visitor(self):
        """Caddy's question before every request to another app (forward_auth): is this the owner?
        204 lets it through. Otherwise Caddy hands our answer to the browser: the login page for a page,
        a plain refusal for the rest. Also refuses what a page of another app sends (see from_another_site):
        the app behind can't tell, because it only sees Caddy."""
        if not auth.via_proxy(self):
            return self.send_error(404)
        if self.from_another_site():
            return self.json({"error": "wrong origin"}, 403)
        if self.logged_in():
            self.send_response(204)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        host = (self.headers.get("Host") or "").rpartition(":")
        is_page = (self.headers.get("X-Forwarded-Method") == "GET" and "text/html" in (self.headers.get("Accept") or ""))
        if not is_page or not host[2].isdigit():
            return self.json({"error": "login required"}, 401)
        there = auth.https_url(host[2], self.headers.get("X-Forwarded-Uri") or "/")
        return self.redirect(auth.https_url(auth.HTTPS_LOGIN_PORT, "/?login=1&next=" + urllib.parse.quote(there, safe="")))

    def restart_app(self, sid):
        if self.refuse_form():
            return None
        row = next((x for x in STORE.get()["services"] if x["id"] == sid), None)
        if row is None or not row["container"] or sid == "home":   # Home couldn't answer while it restarts itself
            return self.send_error(404)
        if not restart_container(row):
            return self.json({"error": f"{row['name']} couldn't be restarted. Try from Dockge."}, 502)
        return self.json({"ok": True})

    def telegram_post(self, parts):
        """Settings, Alerts: connect the bot, a new link, the morning summary, disconnect."""
        if self.refuse_form():
            return None
        body = self.read_json(1024)
        if body is None:
            return None
        try:
            if parts == ["connect"] and isinstance(body.get("token"), str):
                BOT.connect(body["token"].strip())
                return self.json({"ok": True})
            if parts == ["link"]:
                return self.json({"ok": True}) if BOT.new_link() else self.send_error(404)
            if parts == ["morning"] and isinstance(body.get("on"), bool):
                return self.json({"ok": True}) if BOT.set_morning(body["on"]) else self.send_error(404)
            if parts == ["remove"]:
                BOT.remove()
                return self.json({"ok": True})
        except telegram.Refused:
            return self.json({"error": "Telegram doesn't know that token. Copy it again from @BotFather."}, 400)
        except telegram.Problem as e:
            log("telegram not connected:", e)
            return self.json({"error": "Couldn't reach Telegram. Try again in a minute."}, 502)
        except OSError as e:
            log("telegram settings not saved:", e.__class__.__name__)
            return self.json({"error": "Couldn't save the change on the NAS."}, 503)
        return self.json({"error": "bad request"}, 400)

    def is_admin_file(self):
        """Judged on the resolved file, so /%61dmin/ or /x/../admin/ can't slip past."""
        resolved = self.translate_path(self.path)
        return resolved == ADMIN_STATIC or resolved.startswith(ADMIN_STATIC + os.sep)

    def do_HEAD(self):
        if auth.plain_http_gate(self, HTTPS_PORT, http_exempt):
            return
        if self.is_admin_file() and not auth.require_login(self):
            return
        super().do_HEAD()

    def do_GET(self):
        if auth.plain_http_gate(self, HTTPS_PORT, http_exempt):
            return
        path, _, qs = self.path.partition("?")
        q = urllib.parse.parse_qs(qs)
        if path == "/api/passkeys":
            return self.passkey_list()
        if path == "/api/desk":
            if self.desk_denied():
                return None
            with lock:
                data = desk.view(LATEST["attention"], weather.fresh(LATEST["weather"], time.time()), next_trip(), time.time())
            return self.json(data)
        if path == "/api/desk/details":
            if self.desk_denied():
                return None
            return self.json(read_details())
        if path == "/":
            if self.logged_in():   # never back to ?next: another port just refused this cookie, it would loop
                return self.redirect(auth.DEFAULT_NEXT)
            return super().do_GET()
        if path == "/api/public/summary":
            data = guest.summary(LATEST["inputs"], LATEST["arrivals"], time.time(), LATEST["inputs_at"], alert_rules())
            demo = guest.DEMO.get((q.get("demo") or [""])[0])
            return self.json({**data, "status": demo} if demo else data)
        if path == "/tv":   # the TV's WebView gets the page directly, without a redirect to /tv/
            self.path = "/tv/index.html"
            return super().do_GET()
        if path == "/iptv.m3u":
            body = LATEST["iptv"]["playlist"].encode()
            if not body:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "audio/x-mpegurl; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if path == "/api/public/tv":
            data = guest.tv(LATEST["inputs"], LATEST["arrivals"], LATEST["weather"], time.time(), LATEST["inputs_at"], alert_rules())
            demo = guest.DEMO.get((q.get("demo") or [""])[0])
            return self.json({**data, "status": guest.tv_status(demo)} if demo else data)
        if path == "/api/news" and "opened" not in q.get("topic", []):
            topic = (q.get("topic") or ["all"])[0]
            items = [i for i in LATEST["news"] if topic == "all" or i["topic"] == topic]
            data = {"items": items, "updated": LATEST["news_updated"]}
            return self.json({**data, "errors": LATEST["news_errors"]} if self.logged_in() else data)
        if path == "/api/internal/check":
            return self.check_visitor()
        if path == "/api/internal/layout":
            if auth.internal(self):   # another service here, not a client behind the proxy
                return self.json(layout_view())
            return self.json({"error": "login required"}, 401)
        if path.startswith("/api/"):
            if not auth.require_login(self):
                return None
        elif self.is_admin_file():
            if not auth.require_login(self):
                return None
            if self.translate_path(self.path) == ADMIN_STATIC and not path.endswith("/"):
                return self.redirect("/admin/")
        if path == "/api/layout":
            return self.json({**layout_view(), "others": other_apps()})
        if path == "/api/settings":
            view = STORE.get()
            del view["known_containers"]
            for x in view["services"]:
                x["about"] = settings.ABOUT.get(x["id"], "")
            return self.json({**view, "problem": STORE.problem})
        if path == "/api/attention":
            data = {**LATEST["attention"], "push": alert_rules()["push"]}
            if q.get("demo") == ["urgent"]:   # preview the takeover; never stored, never pushed
                data = {**data, "items": [DEMO] + data["items"], "urgent": DEMO}
            elif q.get("demo") == ["many"]:
                data = {**data, "items": DEMO_MANY + data["items"], "urgent": None}
            services = STORE.get()["services"]
            data["items"] = [{**i, "restart": attention.restartable(i, services)} for i in data["items"]]
            work = ((LATEST["inputs"] or {}).get("prom") or {}).get("raid_work")
            return self.json({**data, "updates": pending_updates(), "disks": report.disks(work, time.time())})
        if path == "/api/backups":
            return self.json({"items": backups.view(backups.read(BACKUP_MARKS), time.time())})
        if path == "/api/updates":
            return self.json(updates_view())
        if path == "/api/telegram":
            return self.json(BOT.view())
        if path == "/api/news":   # stories whose link you opened, last 30 days, most recent first
            items = news_db.history(NEWS_DB, opened_only=True, since=time.time() - 30 * 86400)
            return self.json({"items": items, "updated": time.time(), "errors": []})
        if path == "/api/iptv":
            return self.json(iptv_status())
        if path == "/api/iptv/channels":
            with IPTV_LOCK:
                lst = next((x for x in LATEST["iptv"]["lists"] if x["id"] == (q.get("id") or [""])[0]), None)
                return self.json({"channels": iptv.channels(lst)}) if lst else self.send_error(404)
        if path == "/api/arrivals":
            return self.json(LATEST["arrivals"])
        if path.startswith("/api/prom/"):
            url = prom_target(path, qs)
            if not url:
                return self.send_error(404)
            try:
                return self.json(json.loads(get(url)))
            except OSError:
                return self.json({"error": "prometheus unavailable"}, 502)
        if path.startswith("/api/"):
            return self.send_error(404)
        if path in ("/admin/settings", "/admin/settings/"):
            self.path = "/admin/settings.html"
        return super().do_GET()

    def from_another_site(self):
        """SameSite doesn't separate ports, so a page in another app on this NAS would still send our cookie.
        Browsers always send Origin on a cross-origin POST; no Origin means it isn't a page."""
        origin = self.headers.get("Origin")
        if origin is None:
            return False
        try:
            return urllib.parse.urlsplit(origin).netloc.lower() != (self.headers.get("Host") or "").lower()
        except ValueError:
            return True

    def refuse_form(self):
        """Changes that matter take JSON only, which a plain HTML form can't send. True if answered."""
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype == "application/json":
            return False
        self.close_connection = True   # the body stays unread
        self.json({"error": "JSON only"}, 415)
        return True

    def iptv_post(self, parts):
        if parts == ["check"]:
            iptv_ask("all")
            return self.json({"ok": True})
        if len(parts) == 3 and parts[0] == "lists" and parts[2] == "delete":
            return self.json({"ok": True}) if iptv_delete(urllib.parse.unquote(parts[1])) else self.send_error(404)
        if parts not in (["lists"], ["upload"]):
            return self.send_error(404)
        data = self.read_json(IPTV_BODY_LIMIT)
        if data is None:
            return None
        name = str(data.get("name", ""))
        if parts == ["lists"]:
            url = str(data.get("url", "")).strip()
            if not iptv.valid_address(url):
                return self.json({"error": "Use an http or https address"}, 400)
            if any(x.get("url") == url for x in LATEST["iptv"]["lists"]):
                return self.json({"error": "That list is already here"}, 409)
            lst = iptv.new_list("url", name, url)
        else:
            content = str(data.get("content", ""))
            if len(content.encode("utf-8", "replace")) > iptv.FILE_LIMIT or not iptv.parse(content):
                return self.json({"error": "That file has no channels"}, 400)
            lst = iptv.new_list("file", name, name or "playlist.m3u")
            os.makedirs(IPTV_FILES, exist_ok=True)
            with open(iptv_file(lst["id"]), "w", encoding="utf-8") as f:
                f.write(content)
        if not iptv_add(lst):
            if lst["kind"] == "file":
                os.remove(iptv_file(lst["id"]))
            return self.json({"error": f"At most {IPTV_MAX_LISTS} lists"}, 400)
        return self.json({"ok": True, "id": lst["id"]})

    def read_json(self, limit):
        """The request's JSON object, or None after answering 413 or 400."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length > limit:
            self.close_connection = True   # the body stays unread
            self.json({"error": "too big"}, 413)
            return None
        try:
            body = json.loads(self.rfile.read(length)) if length > 0 else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self.json({"error": "bad request"}, 400)
            return None
        return body

    def login(self):
        body = self.read_json(LOGIN_BODY_LIMIT)
        if body is None:
            return None
        if not isinstance(body.get("pw"), str):
            return self.json({"error": "bad request"}, 400)
        if not auth.configured():
            log("login refused:", auth.auth_file(), "is missing or invalid")
            return self.json({"error": "not_configured"}, 503)
        addr, now = self.client_addr(), time.time()
        with login_lock:
            wait = THROTTLE.wait(addr, now)
            if wait:
                return self.json({"error": "wait", "retry_after": wait}, 429)
            if not auth.login_ok(body["pw"]):
                THROTTLE.fail(addr, now)
                return self.json({"error": "wrong"}, 401)
            THROTTLE.reset(addr)
        target = auth.safe_next(body.get("next"), auth.request_hostname(self))
        return self.json({"ok": True, "next": target}, cookie=auth.login_cookie(bool(body.get("remember")), now))

    def change_password(self):
        if self.refuse_form():
            return None
        body = self.read_json(LOGIN_BODY_LIMIT)
        if body is None:
            return None
        current, new = body.get("current"), body.get("new")
        if not isinstance(current, str) or not isinstance(new, str):
            return self.json({"error": "bad request"}, 400)
        if len(new) < auth.MIN_PASSWORD_LEN:
            return self.json({"error": f"Use at least {auth.MIN_PASSWORD_LEN} characters."}, 400)
        addr, now = self.client_addr(), time.time()
        remembered = auth.was_remembered(self.headers.get("Cookie"), now)
        with login_lock:
            wait = THROTTLE.wait(addr, now)
            if wait:
                return self.json({"error": "wait", "retry_after": wait}, 429)
            try:
                changed = auth.change_password(current, new)
            except OSError as e:
                log("password not saved:", e.__class__.__name__)
                return self.json({"error": "Couldn't save the password on the NAS."}, 503)
            if not changed:
                THROTTLE.fail(addr, now)
                return self.json({"error": "wrong"}, 403)   # not 401: this session is still fine
            THROTTLE.reset(addr)
        return self.json({"ok": True}, cookie=auth.login_cookie(remembered, now))

    # --- passkeys: every endpoint is 404 unless HTTPS mode is on and Caddy forwarded the request ---

    def passkeys_available(self):
        return auth.https_on() and auth.via_proxy(self)

    def passkey_bytes(self, body, *keys):
        """The base64url fields as bytes, or None if one is missing or malformed."""
        if not all(isinstance(body.get(k), str) for k in keys):
            return None
        try:
            return [passkeys._unb64url(body[k]) for k in keys]
        except passkeys.PasskeyError:
            return None

    def passkey_list(self):
        if not self.passkeys_available():
            return self.send_error(404)
        if not auth.require_login(self):
            return None
        keep = ("id", "name", "created", "last_used")
        return self.json({"passkeys": [{k: p.get(k) for k in keep} for p in PASSKEYS.all()]})

    def passkey_post(self, path):
        if self.refuse_form():
            return None
        parts = path.strip("/").split("/")
        if path == "/api/passkey/login/options":
            body = self.read_json(PASSKEY_BODY_LIMIT)
            if body is None:
                return None
            return self.json({"publicKey": passkeys.login_options(CHALLENGES.new("login", time.time()))})
        if path == "/api/passkey/login":
            return self.passkey_login()
        if path not in ("/api/passkeys/options", "/api/passkeys") and not (
                len(parts) == 4 and parts[:2] == ["api", "passkeys"] and parts[3] == "remove"):
            return self.send_error(404)
        if not auth.require_login(self):
            return None
        body = self.read_json(PASSKEY_BODY_LIMIT)
        if body is None:
            return None
        if path == "/api/passkeys/options":
            options = passkeys.registration_options(CHALLENGES.new("register", time.time()), PASSKEYS.all())
            return self.json({"publicKey": options})
        if path == "/api/passkeys":
            return self.passkey_register(body)
        try:
            removed = PASSKEYS.remove(urllib.parse.unquote(parts[2]))
        except OSError as e:
            log("passkey not removed:", e.__class__.__name__)
            return self.json({"error": "Couldn't save the change on the NAS."}, 503)
        return self.json({"ok": True}) if removed else self.send_error(404)

    def passkey_register(self, body):
        fields = self.passkey_bytes(body, "clientDataJSON", "attestationObject")
        name = body.get("name")
        if fields is None or not isinstance(name, str):
            return self.json({"error": "bad request"}, 400)
        name = name.strip()
        if not 1 <= len(name) <= passkeys.MAX_NAME or any(ord(c) < 32 or ord(c) == 127 for c in name):
            return self.json({"error": f"Use a name of 1 to {passkeys.MAX_NAME} characters."}, 400)
        if len(PASSKEYS.all()) >= passkeys.MAX_PASSKEYS:
            return self.json({"error": f"You already have {passkeys.MAX_PASSKEYS} passkeys. Remove one first."}, 400)
        now = time.time()
        try:
            entry = passkeys.verify_registration(*fields, lambda c: CHALLENGES.take("register", c, now))
            if PASSKEYS.get(entry["id"]):   # only known once the attestation is parsed
                return self.json({"error": "This passkey is already added."}, 400)
            PASSKEYS.add(entry, name, now)
        except passkeys.PasskeyError as e:
            log("passkey refused:", e)   # the reason stays in the log
            return self.json({"error": "That passkey wasn't accepted. Try again."}, 400)
        except OSError as e:
            log("passkey not saved:", e.__class__.__name__)
            return self.json({"error": "Couldn't save the passkey on the NAS."}, 503)
        return self.json({"ok": True})

    def passkey_login(self):
        body = self.read_json(PASSKEY_BODY_LIMIT)
        if body is None:
            return None
        addr, now = self.client_addr(), time.time()
        with login_lock:
            wait = THROTTLE.wait(addr, now)
            if wait:
                return self.json({"error": "wait", "retry_after": wait}, 429)
            cred_id = body.get("id")
            try:
                fields = self.passkey_bytes(body, "clientDataJSON", "authenticatorData", "signature")
                if fields is None or not isinstance(cred_id, str):
                    raise passkeys.PasskeyError("malformed fields")
                count = passkeys.verify_login(cred_id, *fields, PASSKEYS.get(cred_id),
                                              lambda c: CHALLENGES.take("login", c, now))
            except passkeys.PasskeyError as e:
                log("passkey refused:", e)
                THROTTLE.fail(addr, now)
                return self.json({"error": "wrong"}, 401)
            THROTTLE.reset(addr)
        try:
            PASSKEYS.touch(cred_id, count, now)
        except OSError as e:
            log("passkey use not saved:", e.__class__.__name__)   # the sign-in itself was fine
        target = auth.safe_next(body.get("next"), auth.request_hostname(self))
        return self.json({"ok": True, "next": target}, cookie=auth.login_cookie(bool(body.get("remember")), now))

    def logout_everywhere(self):
        if self.refuse_form():
            return None
        try:
            auth.log_out_everywhere()
        except (OSError, ValueError) as e:
            log("log out everywhere failed:", e.__class__.__name__)
            return self.json({"error": "Couldn't save the change on the NAS."}, 503)
        return self.json({"ok": True}, cookie=auth.logout_cookie())

    def save(self, fn, wake=False):
        """Apply one settings change and answer: 200, 400 if refused, 503 if it couldn't be written."""
        try:
            STORE.update(fn)
        except ValueError as e:
            return self.json({"error": f"Can't save that: {e}."}, 400)
        except OSError as e:
            log("settings not saved:", e)
            return self.json({"error": "Couldn't save the settings on the NAS."}, 503)
        if wake:
            FEEDS_WAKE.set()
        return self.json({"ok": True})

    def settings_post(self, parts):
        if self.refuse_form():
            return None
        body = self.read_json(SETTINGS_BODY_LIMIT)
        if body is None:
            return None
        if parts == ["feeds"]:
            return self.add_feed(body)
        if parts[:1] == ["feeds"] and len(parts) in (2, 3):
            return self.change_feed(parts[1], parts[2:], body)
        if parts == ["alerts"]:
            return self.change_alerts(body)
        if parts[:1] == ["services"] and len(parts) in (2, 3):
            return self.change_service(parts[1], parts[2:], body)
        if parts == ["order"]:
            return self.change_order(body)
        if parts == ["show"]:
            return self.change_show(body)
        return self.send_error(404)

    def change_alerts(self, body):
        if not body or not set(body) <= {*settings.ALERT_LIMITS, "push"}:
            return self.json({"error": "bad request"}, 400)
        return self.save(lambda s: s["alerts"].update(body))

    def change_service(self, sid, action, body):
        row = next((x for x in STORE.get()["services"] if x["id"] == sid), None)
        if row is None:
            return self.send_error(404)
        if action == ["add"]:   # without a page it can't be in the dock, but it is still one of the owner's apps
            return self.save(lambda s: _edit_service(s, sid, state="known", on_dock=row["port"] is not None))
        if action == ["ignore"]:
            if row["state"] != "new":
                return self.json({"error": "Only a new service can be ignored."}, 400)
            return self.save(lambda s: _edit_service(s, sid, state="ignored", on_dock=False))
        if action == ["remove"]:
            if row["running"]:
                return self.json({"error": "Only a service that isn't running can be removed."}, 400)
            return self.save(lambda s: discovery.remove(s, sid))
        if action or not body or not set(body) <= {"name", "port", "on_dock", "scheme"}:
            return self.json({"error": "bad request"}, 400)
        changes = dict(body)
        if "name" in changes:
            if not isinstance(changes["name"], str):
                return self.json({"error": "Enter a name."}, 400)
            changes["name"] = changes["name"].strip()
        if changes.get("on_dock") is True:
            changes["state"] = "known"
        return self.save(lambda s: _edit_service(s, sid, **changes))

    def change_order(self, body):
        name, ids = body.get("list"), body.get("ids")
        if name != "dock" and name not in SHOW_LISTS or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return self.json({"error": "bad request"}, 400)

        def reorder(s):
            if name == "dock":   # only the settled rows have an order; new and ignored ones stay after them
                rows = [x for x in s["services"] if x["state"] == "known"]
                rest = [x for x in s["services"] if x["state"] != "known"]
                s["services"] = _in_order(rows, ids) + rest
            else:
                items = SHOW_LISTS[name](s)
                items[:] = _in_order(items, ids)
        return self.save(reorder)

    def change_show(self, body):
        name, iid, show = body.get("list"), body.get("id"), body.get("show")
        if name not in SHOW_LISTS or not isinstance(show, bool):
            return self.json({"error": "bad request"}, 400)

        def switch(s):
            row = next((x for x in SHOW_LISTS[name](s) if x["id"] == iid), None)
            if row is None:
                raise ValueError("unknown item")
            row["show"] = show
        return self.save(switch)

    def add_feed(self, body):
        url, topic, lang = body.get("url"), body.get("topic"), body.get("lang")
        try:
            scheme = urllib.parse.urlsplit(url.strip()).scheme if isinstance(url, str) else ""
        except ValueError:
            scheme = ""
        if scheme not in ("http", "https"):
            return self.json({"error": "Enter an address starting with http:// or https://."}, 400)
        url = url.strip()
        if topic not in settings.TOPICS or lang not in settings.LANGS:
            return self.json({"error": "Choose a topic and a language."}, 400)
        if any(f["url"] == url for f in STORE.get()["feeds"]):
            return self.json({"error": "That feed is already on the list."}, 400)
        try:
            data = get_limited(url)
        except (OSError, ValueError, http.client.HTTPException):
            return self.json({"error": "Couldn't read that address."}, 400)
        try:
            title = feeds.check(data)
        except ValueError:
            return self.json({"error": "That address isn't an RSS or Atom feed."}, 400)
        name = title or (urllib.parse.urlsplit(url).hostname or url).removeprefix("www.")
        new = {"id": settings.feed_id(url), "name": name[:FEED_NAME_LIMIT], "url": url, "topic": topic, "lang": lang, "enabled": True}

        def add(s):
            if any(f["url"] == url for f in s["feeds"]):   # checked again: the fetch ran outside the lock
                return False
            s["feeds"].append(new)
            return None
        return self.save(add, wake=True)

    def change_feed(self, fid, action, body):
        if not any(f["id"] == fid for f in STORE.get()["feeds"]):
            return self.send_error(404)
        if action == ["remove"]:
            return self.save(lambda s: s.update(feeds=[f for f in s["feeds"] if f["id"] != fid]), wake=True)
        if action or not isinstance(body.get("enabled"), bool):
            return self.json({"error": "bad request"}, 400)

        def switch(s):
            for f in s["feeds"]:
                if f["id"] == fid:
                    f["enabled"] = body["enabled"]
        return self.save(switch, wake=True)

    def do_POST(self):
        if auth.plain_http_gate(self, HTTPS_PORT, lambda path: False):   # the HTTP exceptions are GET-only
            return
        path = self.path.split("?")[0]
        if path.startswith("/api/passkey") and not self.passkeys_available():
            self.close_connection = True   # the body stays unread
            return self.send_error(404)
        if self.from_another_site():
            self.close_connection = True   # the body stays unread
            return self.json({"error": "wrong origin"}, 403)
        if path == "/api/desk/battery":
            return self.desk_battery()
        if path == "/api/login":
            return self.login()
        if path == "/api/logout":
            return self.json({"ok": True}, cookie=auth.logout_cookie())
        if path.startswith("/api/passkey"):
            return self.passkey_post(path)
        if not auth.require_login(self):
            return None
        parts = path.strip("/").split("/")
        if path == "/api/account/password":
            return self.change_password()
        if path == "/api/account/logout-everywhere":
            return self.logout_everywhere()
        if parts[:2] == ["api", "iptv"]:
            return self.iptv_post(parts[2:])
        if len(parts) == 4 and parts[:2] == ["api", "apps"] and parts[3] == "restart":
            return self.restart_app(urllib.parse.unquote(parts[2]))
        if parts[:2] == ["api", "telegram"]:
            return self.telegram_post(parts[2:])
        if parts[:2] == ["api", "settings"]:
            return self.settings_post([urllib.parse.unquote(x) for x in parts[2:]])
        if len(parts) == 4 and parts[:2] == ["api", "news"] and parts[3] == "open":
            ok = news_db.mark_opened(NEWS_DB, urllib.parse.unquote(parts[2]), time.time())
            return self.json({"ok": True}) if ok else self.send_error(404)
        if len(parts) == 4 and parts[:2] == ["api", "attention"] and parts[3] in ("dismiss", "ack"):
            cid = urllib.parse.unquote(parts[2])
            with lock:
                ok = (attention.dismiss if parts[3] == "dismiss" else attention.ack)(STATE, cid)
                if ok:
                    try:
                        save_state()
                    except OSError as e:
                        log("state not saved:", e)
                    items, urgent, _ = attention.evaluate({}, STATE, time.time(), alert_rules())   # no inputs: only re-render
                    LATEST["attention"] = {**LATEST["attention"], "items": items, "urgent": urgent}
            return self.json({"ok": True}) if ok else self.send_error(404)
        return self.send_error(404)

    def end_headers(self):
        if not any(h.startswith(b"Cache-Control") for h in getattr(self, "_headers_buffer", [])):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """A page closed while loading is not an error worth a traceback in the log."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def make_server(port):
    os.makedirs(DATA, exist_ok=True)
    news_db.init(NEWS_DB)
    return Server(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    load_state()
    load_iptv()
    load_updates()
    auth.startup_check(log)
    for fn, every in ((attention_tick, 30), (arrivals_tick, 60), (weather_tick, 1800), (updates_tick, 3600), (episodes_tick, 300)):
        threading.Thread(target=loop, args=(fn, every), daemon=True).start()
    threading.Thread(target=feeds_loop, daemon=True).start()
    threading.Thread(target=BOT.run, daemon=True).start()
    IPTV_WAKE.set()   # first look right after starting
    threading.Thread(target=iptv_loop, daemon=True).start()
    log("home on port", PORT)
    make_server(PORT).serve_forever()
