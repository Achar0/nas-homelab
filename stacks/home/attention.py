"""What needs attention: rules from the design, as pure functions.

evaluate(inputs, state, now) turns the latest readings into pinned items, at most one urgent
takeover, and the pushes to send. `state` (persisted by the server) remembers each incident:
when it started, whether it was pushed, resolved, dismissed or acknowledged.

An incident is one continuous stretch of a condition. When it clears it stays listed as
resolved for 24 h; if it comes back later it is a new incident (alerts and pushes again).
"""
import backups

KEEP_RESOLVED = 24 * 3600
KEEP_UNCHECKED = 7 * 24 * 3600  # its source stopped answering for good: nothing can resolve it any more
NETWATCH_ACTIVE = 300          # a Netwatch entry seen in the last 5 min counts as ongoing
# What the owner can change in Settings (see settings.py for the allowed ranges)
DEFAULT_RULES = {"free_pct": 15, "service_down_min": 2, "intrusion_min": 3, "hot_c": 50, "slow_pct": 50}
PUSH_COOLDOWN = 3600           # the same problem pushes at most once an hour (flapping services)
PUSH_CAP_PER_HOUR = 10         # and never more than 10 urgent pushes an hour in total (scans from many IPs)
LEVELS = {"urgent": 0, "normal": 1}
MEMORY_FREE_PCT = 10            # below this the NAS starts to stall; in normal use it never goes under 23
MEMORY_URGENT_S = 120
EPISODES_STOPPED_S = 6 * 3600    # AutoBangumi normally looks every 15 minutes
STUCK_S = 12 * 3600            # a download nobody has sent anything for
UGOS_APPS = ("qbittorrent", "theater", "firefox", "dockge")   # restarted from UGOS: Dockge doesn't manage these (or itself)
DRIVES = {"sda": "Disk 1", "sdb": "Disk 2", "nvme0": "NVMe"}   # the names Mission Control shows


def _cond(cid, src, level, title, detail, app, since=None, urgent_after=None, live=True, container=None):
    # live=False: still listed (recently seen) but not evidence that it is *still* happening,
    # so it can never escalate on its own. container: the one a restart would help
    return {"id": cid, "src": src, "level": level, "title": title, "detail": detail, "app": app,
            "since": since, "urgent_after": urgent_after, "live": live, "container": container}


def _netwatch(nw, now, rules):
    out = []
    for it in nw.get("items") or []:
        if not it.get("flag") or it.get("scope") != "internet":
            continue
        if not (it.get("live") or now - it.get("last", 0) < NETWATCH_ACTIVE):
            continue
        where = ", ".join(x for x in ((it.get("geo") or {}).get("city"), (it.get("geo") or {}).get("country")) if x)
        what = ", ".join(it.get("services") or [])
        detail = f"{it['ip']}{f' ({where})' if where else ''} · {what} · {it['flag'][0]}"
        if it.get("dir") == "in":
            # timed from when *we* first see it ongoing: Netwatch's `first` spans 24 h and would
            # turn an old sighting plus a new one into a fake 3-hour attack
            out.append(_cond(f"intrusion:{it['ip']}", "netwatch", "normal", "Possible intrusion", detail, "netwatch",
                             urgent_after=rules["intrusion_min"] * 60, live=bool(it.get("live"))))
        else:
            out.append(_cond(f"flagged-out:{it['ip']}", "netwatch", "normal", "Connection to a flagged address",
                             detail, "netwatch"))
    return out


def _kuma(kuma, now, rules):
    # `app` is where it can be fixed, not who noticed
    return [_cond(f"kuma-down:{name}", "kuma", "normal", f"{name} is down", "It stopped answering. A restart usually fixes it.",
                  "ugos" if any(a in name.lower() for a in UGOS_APPS) else "dockge", urgent_after=rules["service_down_min"] * 60)
            for name, status in kuma.items() if status == 0]


def _drive(dev):
    return DRIVES.get(dev, f"Drive {dev}")


def _prom(p, now, rules):
    out = []
    if p.get("md_active") is not None and p.get("md_required") and p["md_active"] < p["md_required"]:
        out.append(_cond("raid", "prom", "urgent", "RAID degraded",
                         f"Only {p['md_active']} of {p['md_required']} drives is working. Your files are still there: replace the broken drive soon.", "ugos"))
    for dev, ok in (p.get("smart_status") or {}).items():
        if ok == 0:
            out.append(_cond(f"smart:{dev}", "prom", "urgent", f"{_drive(dev)} is failing",
                             "Its own health check failed. Back up what matters, then replace it.", "ugos"))
    # Found while reading, mostly by the monthly check. The count is in the id: more damage is a new alert
    if p.get("disk_errors"):
        n = int(p["disk_errors"])
        out.append(_cond(f"damage:{n}", "prom", "urgent", "Some files are damaged",
                         f"The disks gave back wrong data {n} time{'s' if n > 1 else ''}. On the PC, scripts/nas-check.sh status says which files: "
                         "bring those back from a snapshot.", "ugos"))
    if p.get("raid_differs"):
        out.append(_cond("raid-differs", "prom", "normal", "The two disks aren't identical",
                         f"{max(1, round(p['raid_differs'] / 2))} KB differ. Your files still open. Run the disk check again: if this stays, a disk may be wearing out.", "ugos"))
    for dev, t in (p.get("drive_temp") or {}).items():
        if t is not None and t > rules["hot_c"]:
            out.append(_cond(f"hot:{dev}", "prom", "normal", f"{_drive(dev)} is running hot",
                             f"{round(t)} °C. Check that the fan turns and nothing blocks the air.", "mission"))
    if p.get("mem_free_pct") is not None and p["mem_free_pct"] < MEMORY_FREE_PCT:
        name, used, container = p.get("mem_top") or (None, 0, None)
        who = f" {name} uses the most: {used / 1e9:.1f} GB. Restarting it frees it." if name else ""
        out.append(_cond("memory", "prom", "normal", "The NAS is running out of memory",
                         f"{round(p['mem_free_pct'])}% left, so everything gets slow.{who}", "mission",
                         urgent_after=MEMORY_URGENT_S, container=container))
    if p.get("free_ratio") is not None and p["free_ratio"] * 100 < rules["free_pct"]:
        out.append(_cond("space", "prom", "normal", "Free space low", f"{round(p['free_ratio'] * 100)}% left. Delete files you no longer need.", "ugos"))
    last, med = p.get("speed_last"), p.get("speed_median")
    if last and med and last < rules["slow_pct"] / 100 * med:
        out.append(_cond("speed", "prom", "normal", "Slow internet",
                         f"{round(last / 1e6)} Mb/s in the last test, usually {round(med / 1e6)}. Test again to be sure.", "speedtest"))
    return out


def _restarts(r, now, rules):
    return [_cond(f"restarts:{name}", "docker", "urgent", f"{name} keeps restarting", f"{n} restarts in 10 minutes. Its log says why.", "dockge")
            for name, n in r.items() if n >= 3]


def _broken(apps, now, rules):
    """apps: [{"container", "name", "why"}]. Never urgent: what stays stopped was usually stopped on purpose."""
    said = {"stopped": ("has stopped", "It doesn't start again by itself. Press Restart if you didn't stop it yourself."),
            "unhealthy": ("isn't working properly", "It runs, but its own check fails. A restart usually fixes it.")}
    return [_cond(f"{a['why']}:{a['container']}", "docker", "normal", f"{a['name']} {said[a['why']][0]}", said[a["why"]][1],
                  "ugos" if any(x in a["container"] for x in UGOS_APPS) else "dockge", container=a["container"]) for a in apps]


def _stuck(downloads, now, rules):
    out = []
    for d in downloads:
        if d.get("stalled") and d.get("idle_since") and now - d["idle_since"] > STUCK_S:
            name = f"{d['show']} {d['ep']}".strip()
            out.append(_cond(f"stuck:{name}", "qbt", "normal", "A download is stuck",
                             f"{name} is at {int(d['progress'] * 100)}% and nobody is sending it. Look for another version.", "qbittorrent"))
    return out


def _episodes(e, now, rules):
    """e: what episodes.check() found. A restart makes AutoBangumi look again at once."""
    def card(cid, title, detail, since=None):
        return _cond(cid, "autobangumi", "normal", title, detail, "autobangumi", since=since, container="autobangumi-7892")

    if e["looked"] and now - e["looked"] > EPISODES_STOPPED_S:   # then nothing else here can be trusted
        return [card("episodes-stopped", "New episodes aren't being looked for",
                     f"AutoBangumi last looked {round((now - e['looked']) / 3600)} hours ago. A restart usually fixes it.")]
    out = [card(f"episodes-feed:{host}", "The episode list can't be read",
                f"{host} hasn't answered AutoBangumi for hours. New episodes will come when it's back.") for host in e["failing"]]
    return out + [card(f"episode:{m['name']}", "An episode didn't download",
                       f"{m['name']} is out, but AutoBangumi couldn't get it. Press Restart to try again.", m["since"]) for m in e["missing"]]


def _backups(marks, now, rules):
    out = []
    for b in backups.view(marks, now):
        if b["late"]:
            days = int((now - b["last"]) / backups.DAY)
            title = "Time to check the disks" if b["id"] == "disks" else f"{b['name']}: no backup for {days} days"
            out.append(_cond(f"backup:{b['id']}", "backups", "normal", title, b["how"],
                             "dockge" if b["id"] == "documents" else None))
    return out


RULES = {"netwatch": _netwatch, "kuma": _kuma, "prom": _prom, "restarts": _restarts, "broken": _broken, "stuck": _stuck, "episodes": _episodes,
         "backups": _backups}
SRC_OF_INPUT = {"netwatch": "netwatch", "kuma": "kuma", "prom": "prom", "restarts": "docker", "broken": "docker", "stuck": "qbt", "episodes": "autobangumi",
                "backups": "backups"}


def restartable(item, services):
    """The id of the app a Restart button on this card would restart, or None. Never Home: it couldn't answer."""
    if item["resolved"]:
        return None
    apps = [s for s in services if s["container"] and s["id"] != "home"]
    kind, _, name = item["id"].partition(":")
    if kind == "kuma-down":   # the monitor's name contains the app's: the longest match wins
        hits = [s for s in apps if s["name"].lower() in name.lower()]
        return max(hits, key=lambda s: len(s["name"]))["id"] if hits else None
    return next((s["id"] for s in apps if s["container"] == item.get("container")), None)


def conditions(inputs, now, rules=DEFAULT_RULES):
    """What is wrong right now, whatever has been dismissed: ({id: condition}, sources that answered)."""
    active, known_srcs = {}, set()
    for key, rule in RULES.items():
        data = inputs.get(key)
        if data is None:
            continue   # source unavailable: neither raise nor resolve its incidents
        known_srcs.add(SRC_OF_INPUT[key])
        for c in rule(data, now, rules):
            active[c["id"]] = c
    # One problem, one card: Kuma's "X is down" can become urgent, so it wins over "X has stopped"
    down = [cid.partition(":")[2].lower() for cid in active if cid.startswith("kuma-down:")]
    for a in inputs.get("broken") or []:
        if any(name in a["name"].lower() or a["name"].lower() in name for name in down):
            active.pop(f"{a['why']}:{a['container']}", None)
    return active, known_srcs


def evaluate(inputs, state, now, rules=DEFAULT_RULES):
    incidents = state.setdefault("incidents", {})
    active, known_srcs = conditions(inputs, now, rules)

    pushes = []
    last_push = state.setdefault("last_push", {})
    log = state["push_log"] = [t for t in state.get("push_log", []) if now - t < 3600]
    for cid, c in active.items():
        inc = incidents.get(cid)
        if inc is None or inc.get("resolved_at") is not None:   # new incident
            inc = incidents[cid] = {"started": c["since"] or now, "pushed": False, "dismissed": False,
                                    "acked": False, "resolved_at": None, "live_since": None}
        if c["live"] and inc.get("live_since") is None:
            inc["live_since"] = now
        level = c["level"]
        if (c["urgent_after"] is not None and c["live"] and inc.get("live_since") is not None
                and now - inc["live_since"] >= c["urgent_after"]):
            level = "urgent"
        if level == "urgent" and inc.get("level") == "normal":
            inc["dismissed"] = inc["acked"] = False   # escalated: a dismissal of the mild version doesn't count
        inc.update(level=level, title=c["title"], detail=c["detail"], src=c["src"], app=c["app"], container=c["container"])
        if level == "urgent" and not inc["pushed"]:
            inc["pushed"] = True
            if now - last_push.get(cid, 0) >= PUSH_COOLDOWN and len(log) < PUSH_CAP_PER_HOUR:
                last_push[cid] = now
                log.append(now)
                pushes.append({"id": cid, "title": c["title"], "detail": c["detail"]})
    for cid in [k for k, t in last_push.items() if now - t > PUSH_COOLDOWN]:
        del last_push[cid]

    # Kuma "pending" (2) means still retrying: neither down nor proof that it works again
    pending = {f"kuma-down:{name}" for name, status in (inputs.get("kuma") or {}).items() if status == 2}
    for cid, inc in list(incidents.items()):
        if inc.get("src") in known_srcs:
            inc["src_seen"] = now
        elif inc.get("resolved_at") is None and cid != "raid" and not cid.startswith(("smart:", "damage:")):
            # a failing drive stays listed until something says it is fine
            if now - inc.setdefault("src_seen", now) > KEEP_UNCHECKED:
                del incidents[cid]
                continue
        if cid in pending:
            continue
        if cid not in active and inc.get("resolved_at") is None and inc.get("src") in known_srcs:
            inc["resolved_at"] = now
            if inc.get("level") == "urgent" and not inc.get("pushed"):
                inc["level"] = "normal"
        if inc.get("resolved_at") is not None and now - inc["resolved_at"] > KEEP_RESOLVED:
            del incidents[cid]

    items = [{"id": cid, "level": inc["level"], "title": inc["title"], "detail": inc["detail"], "app": inc["app"],
              "container": inc.get("container"), "since": inc["started"], "resolved": inc["resolved_at"] is not None, "acked": bool(inc.get("acked"))}
             for cid, inc in incidents.items() if not inc["dismissed"]]
    # priority: active urgent, acknowledged urgent (banner), normal, then resolved; newest first within each
    items.sort(key=lambda i: (i["resolved"], LEVELS[i["level"]], i["acked"], -i["since"]))
    urgent = next((i for i in items if i["level"] == "urgent" and not i["resolved"]
                   and not incidents[i["id"]]["acked"]), None)
    return items, urgent, pushes


def _mark(state, cid, field):
    inc = state.get("incidents", {}).get(cid)
    if inc is None:
        return False
    inc[field] = True
    return True


def dismiss(state, cid):
    """Hide an item until its condition clears and comes back."""
    return _mark(state, cid, "dismissed")


def ack(state, cid):
    """Close the urgent takeover (the item stays pinned while the problem lasts)."""
    return _mark(state, cid, "acked")
