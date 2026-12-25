"""Mission Control collector: container + service metrics for Prometheus.

Every 15 s it asks Docker (read-only proxy), qBittorrent, AdGuard and Tailscale,
and every 5 minutes Speedtest Tracker, for their numbers and serves them on
127.0.0.1:9101/metrics.
One broken source never hides the others: it just reports mc_up{source=...} 0.
"""
import base64
import http.client
import http.cookiejar
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sources

E = os.environ.get
PORT = int(E("PORT", "9101"))
POLL_S = 15
SPEED_S = 300         # a speed test is made every six hours, and each question makes Speedtest write to the disks
DOCKER = E("DOCKER_URL", "http://127.0.0.1:2375")   # or the path of the read-only proxy's socket
QBT = E("QBT_URL", "http://127.0.0.1:8888")
ADGUARD = E("ADGUARD_URL", "http://127.0.0.1:8080")
SPEEDTEST = E("SPEEDTEST_URL", "http://127.0.0.1:8765")
TS_SOCKET = E("TAILSCALE_SOCKET", "/ts/tailscaled.sock")


def get_json(url, headers=None, opener=None, timeout=10):
    req = urllib.request.Request(url, headers=headers or {})
    with (opener.open(req, timeout=timeout) if opener else urllib.request.urlopen(req, timeout=timeout)) as r:
        return json.loads(r.read())


class _UnixHTTP(http.client.HTTPConnection):
    """HTTP over a Unix socket file (Tailscale, the Docker proxy)."""
    def __init__(self, path):
        super().__init__("localhost", timeout=10)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def get_docker(path):
    if not DOCKER.startswith("/"):
        return get_json(DOCKER + path)
    c = _UnixHTTP(DOCKER)
    try:
        c.request("GET", path)
        r = c.getresponse()
        if r.status != 200:
            raise OSError(f"docker answered {r.status}")
        return json.loads(r.read())
    finally:
        c.close()


def fetch_docker():
    containers = [c for c in get_docker("/containers/json") if c["State"] == "running"]

    def one(c):  # stream=false waits ~1 s so precpu_stats is filled
        try:
            return c["Id"], get_docker(f"/containers/{c['Id']}/stats?stream=false")
        except OSError:  # removed/recreated between the list and this call: skip just this one
            return c["Id"], None

    with ThreadPoolExecutor(8) as pool:
        stats = dict(pool.map(one, containers))
    return sources.parse_docker(containers, stats)


class Qbt:
    """qBittorrent Web API session: keeps the login cookie, logs in again when it expires."""

    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.addheaders = [("Referer", QBT)]

    def login(self):
        body = urllib.parse.urlencode({"username": E("QBT_USER", ""), "password": E("QBT_PASS", "")}).encode()
        if self.op.open(QBT + "/api/v2/auth/login", body, timeout=10).read() != b"Ok.":
            raise RuntimeError("qBittorrent login refused")

    def get(self, path):
        try:
            return get_json(QBT + path, opener=self.op)
        except urllib.error.HTTPError as e:
            if e.code != 403:
                raise
            self.login()
            return get_json(QBT + path, opener=self.op)

    def __call__(self):
        return sources.parse_qbt(self.get("/api/v2/transfer/info"), self.get("/api/v2/torrents/info"),
                                 self.get("/api/v2/sync/maindata"))


def fetch_adguard():
    auth = base64.b64encode(f"{E('ADGUARD_USER', '')}:{E('ADGUARD_PASS', '')}".encode()).decode()
    return sources.parse_adguard(get_json(ADGUARD + "/control/stats", {"Authorization": "Basic " + auth}))


_last_speed = []   # the last finished test: while the next one runs, "latest" has no numbers yet


def fetch_speedtest():
    headers = {"Authorization": "Bearer " + E("SPEEDTEST_KEY", ""), "Accept": "application/json"}
    _last_speed[:] = sources.parse_speedtest(get_json(SPEEDTEST + "/api/v1/results/latest", headers, timeout=25)) or _last_speed
    return list(_last_speed)


def every(seconds, fetch):
    """The same answer for a while. A failure isn't kept: the next round asks again."""
    kept = {}

    def ask():
        if not kept or time.monotonic() - kept["at"] >= seconds:
            kept.clear()
            kept.update(out=fetch(), at=time.monotonic())
        return kept["out"]
    return ask


def fetch_tailscale():
    c = _UnixHTTP(TS_SOCKET)
    c.request("GET", "/localapi/v0/status", headers={"Host": "local-tailscaled.sock"})
    r = c.getresponse()
    if r.status != 200:
        raise RuntimeError(f"tailscale status {r.status}")
    return sources.parse_tailscale(json.loads(r.read()), now=int(time.time()))


def collect_all(fetchers):
    """Run every fetcher in parallel; a failing one only flips its mc_up to 0."""
    def one(item):
        name, fetch = item
        try:
            return [*fetch(), ("mc_up", {"source": name}, 1)]
        except Exception as e:  # noqa: BLE001 - any failure of one source must not stop the rest
            print(time.strftime("%H:%M:%S"), name, "failed:", e, flush=True)
            return [("mc_up", {"source": name}, 0)]

    if not fetchers:
        return []
    with ThreadPoolExecutor(len(fetchers)) as pool:
        return [m for chunk in pool.map(one, fetchers.items()) for m in chunk]


FETCHERS = {"docker": fetch_docker, "qbittorrent": Qbt(), "adguard": fetch_adguard,
            "speedtest": every(SPEED_S, fetch_speedtest), "tailscale": fetch_tailscale}
latest = {"text": ""}


def worker():
    while True:
        latest["text"] = sources.render(collect_all(FETCHERS))
        time.sleep(POLL_S)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = latest["text"].encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
