"""Notice containers that appear on the NAS, for the Services & dock section of Settings. Pure.

Docker can't always say where a web page lives: a host-network container reports no ports, and
one with several doesn't say which is the page. So the row asks the owner when it isn't clear.
Nothing here ever puts a service on the dock.
"""
import re

import settings

NO_PAGE = {"caddy", "iphone-backup", "tailscale", "dockerproxy", "paperless-broker", "paperless-exporter"}   # nothing to open: never offered
_LOOPBACK = ("127.0.0.1", "::1")
_NAME_PORT = re.compile(r"-(\d{2,5})$")
_RECREATING = re.compile(r"[0-9a-f]{12}_")   # Compose renames the old container like this for a few seconds


def name_port(name):
    """9000 for "thing-9000". None if there is no usable number (so "app-1" isn't a port)."""
    m = _NAME_PORT.search(name)
    port = int(m.group(1)) if m else 0
    return port if 1 <= port <= 65535 else None


def published_ports(container):
    """Ports reachable from other machines, each once, sorted."""
    return sorted({p["PublicPort"] for p in container.get("Ports") or []
                   if p.get("PublicPort") and p.get("IP") not in _LOOPBACK})


def _friendly(name):
    words = re.sub(r"[-_.]+", " ", _NAME_PORT.sub("", name)).strip()
    return (words.title() or name)[:settings.NAME_LIMIT]


def _new_row(name, container):
    ports = published_ports(container)
    port = ports[0] if len(ports) == 1 else (name_port(name) if not ports else None)
    row = settings.service(f"c-{name}", _friendly(name), settings.PLAIN_ICON, True, port, name, on_dock=False)
    row.update(state="new", port_options=ports if len(ports) > 1 else [])
    return row


def _names(containers):
    """{container name: running?}"""
    return {c["Names"][0].lstrip("/"): c.get("State") == "running" for c in containers if c.get("Names")}


# Just stopped: it may be an update in progress. "Created" was never started: nobody misses it
_STOPPED = re.compile(r"^(?:Exited|Dead).* (?:[2-9]|\d\d) minutes ago$|^(?:Exited|Dead).*(?:hour|day|week|month|year)s? ago$")


def not_working(containers, ignored=()):
    """[(container name, "stopped" or "unhealthy")] for the ones that should be running."""
    out = []
    for c in containers:
        name, status = (c.get("Names") or [""])[0].lstrip("/"), c.get("Status") or ""
        if not name or name in ignored or _passing(name):
            continue
        if _STOPPED.match(status):
            out.append((name, "stopped"))
        elif "(unhealthy)" in status:
            out.append((name, "unhealthy"))
    return out


def _passing(name):
    return bool(_RECREATING.match(name or ""))


def _drop_leftovers(cfg, names):
    """Forget rows once made from such a name, and new ones whose container no longer exists (a one-off
    `docker run`). True if there were any. Rows the owner settled stay."""
    gone = {s["container"] for s in cfg["services"]
            if s["container"] and s["state"] == "new" and (s["container"] not in names or s["container"] in NO_PAGE)}
    rows = [s for s in cfg["services"] if s["container"] not in gone
            and not (_passing(s["container"]) and s["state"] != "known")]
    known = [n for n in cfg["known_containers"] or [] if n not in gone and not _passing(n)]
    changed = len(rows) != len(cfg["services"]) or len(known) != len(cfg["known_containers"] or [])
    if changed:
        cfg["services"], cfg["known_containers"] = rows, known
    return changed


def apply(cfg, containers):
    """Update cfg from a Docker listing. True if it changed. None means Docker couldn't be read: change nothing."""
    if containers is None:
        return False
    containers = [c for c in containers if not (c.get("Names") and _passing(c["Names"][0].lstrip("/")))]
    names = _names(containers)
    changed = _drop_leftovers(cfg, names)
    if cfg["known_containers"] is None:   # first scan: everything already here is known, not new
        cfg["known_containers"] = sorted(names)
        changed = True
    for c in containers:
        name = c["Names"][0].lstrip("/") if c.get("Names") else None
        if name and name not in cfg["known_containers"]:
            cfg["known_containers"].append(name)
            # Without a network it can't have a page (the docker proxy): known, but no row
            offline = (c.get("HostConfig") or {}).get("NetworkMode") == "none"
            if not offline and name not in NO_PAGE and not any(s["container"] == name for s in cfg["services"]):
                cfg["services"].append(_new_row(name, c))
            changed = True
    for s in cfg["services"]:
        if s["container"] and s["running"] != names.get(s["container"], False):
            s["running"] = names.get(s["container"], False)
            changed = True
    return changed


def remove(cfg, service_id):
    """Drop a row. Its container is forgotten too, so it shows as new if it ever comes back."""
    row = next((s for s in cfg["services"] if s["id"] == service_id), None)
    if row is None:
        return
    cfg["services"].remove(row)
    if row["container"] and cfg["known_containers"] and row["container"] in cfg["known_containers"]:
        cfg["known_containers"].remove(row["container"])
