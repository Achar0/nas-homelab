"""Is there a newer version of each app? Asks once a day where the images come from. Downloads nothing.

A tag that moves ("latest", "2") has an update when the registry's digest for it is not the one we run.
A fixed version ("3.6.3") has one when the project's latest release on GitHub is newer.
Images built here have no origin, and UGREEN's own apps are updated by UGOS: both are left out.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

UA = {"User-Agent": "nas-home/1.0"}
LIMIT = 3_000_000
ACCEPT = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"))
RELEASES = {   # image -> the project on GitHub
    "library/caddy": "caddyserver/caddy",
    "paperless-ngx/paperless-ngx": "paperless-ngx/paperless-ngx",
    "prom/prometheus": "prometheus/prometheus",
    "prom/node-exporter": "prometheus/node_exporter",
    "prometheuscommunity/smartctl-exporter": "prometheus-community/smartctl_exporter",
}
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse_image(ref):
    """"adguard/adguardhome:latest" -> (registry, repository, tag). None if it is only an image id."""
    ref = ref.split("@")[0]
    if ref.startswith("sha256:"):
        return None
    first, _, rest = ref.partition("/")
    if rest and ("." in first or ":" in first or first == "localhost"):
        registry, name = first, rest
    else:
        registry, name = "registry-1.docker.io", ref if rest else f"library/{ref}"
    repo, _, tag = name.partition(":")
    return registry, repo, tag or "latest"


def image_name(ref):
    """"prom/node-exporter:v1.9.1" -> "Node Exporter": what to call a container that isn't one of Home's apps."""
    parsed = parse_image(ref)
    return re.sub(r"[-_]+", " ", parsed[1].rsplit("/", 1)[-1]).title() if parsed else ""


def version(tag):
    m = _VERSION.match(tag or "")
    return tuple(int(x) for x in m.groups()) if m else None


def newer(current, latest):
    """True when both are plain versions and latest is higher."""
    a, b = version(current), version(latest)
    return bool(a and b and b > a)


def _open(url, headers=None, method="GET"):
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError("https only")
    req = urllib.request.Request(url, headers={**UA, **(headers or {})}, method=method)
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.headers, r.read(LIMIT)


def _token(challenge, fetch):
    """The anonymous pass a registry asks for in its 401 answer."""
    parts = dict(re.findall(r'(\w+)="([^"]*)"', challenge or ""))
    if "realm" not in parts:
        raise ValueError("no way to log in")
    query = urllib.parse.urlencode({k: parts[k] for k in ("service", "scope") if k in parts})
    data = json.loads(fetch(f"{parts['realm']}?{query}")[1])
    return data.get("token") or data["access_token"]


def remote_digest(registry, repo, tag, fetch=_open):
    url, accept = f"https://{registry}/v2/{repo}/manifests/{tag}", {"Accept": ACCEPT}
    try:
        headers, _ = fetch(url, accept, "HEAD")
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise
        token = _token(e.headers.get("WWW-Authenticate"), fetch)
        headers, _ = fetch(url, {**accept, "Authorization": f"Bearer {token}"}, "HEAD")
    return headers["Docker-Content-Digest"]


def latest_release(project, fetch=_open):
    return json.loads(fetch(f"https://api.github.com/repos/{project}/releases/latest",
                            {"Accept": "application/vnd.github+json"})[1])["tag_name"]


def check_one(ref, digests, fetch=_open):
    """What is newer than the image we run: a version number, "" when it is only known to be newer, None when nothing is."""
    parsed = parse_image(ref)
    if parsed is None or not digests:
        return None   # built here, or its name is gone
    registry, repo, tag = parsed
    if version(tag):
        latest = latest_release(RELEASES[repo], fetch) if repo in RELEASES else tag
        return latest.removeprefix("v") if newer(tag, latest) else None
    remote = remote_digest(registry, repo, tag, fetch)
    return None if any(d.endswith("@" + remote) for d in digests) else ""


def check(rows, fetch=_open, log=lambda *a: None):
    """rows: [{"container", "stack", "ref", "image", "digests"}]. The ones with an update, one per stack and image."""
    out, seen = [], {}
    for r in rows:
        if r["ref"].startswith("ugreen/"):
            continue
        key = (r["ref"], tuple(sorted(r["digests"])))
        if key not in seen:
            try:
                seen[key] = check_one(r["ref"], r["digests"], fetch)
            except Exception as e:  # noqa: BLE001 - one registry down must not hide the others
                log("update check failed for", r["ref"], type(e).__name__)
                seen[key] = None
            if seen[key] is not None:
                parsed = parse_image(r["ref"])
                out.append({"container": r["container"], "name": image_name(r["ref"]), "stack": r["stack"], "image": r["image"],
                            "current": parsed[2].removeprefix("v") if version(parsed[2]) else "", "latest": seen[key]})
    return out
