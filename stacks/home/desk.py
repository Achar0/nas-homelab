"""Desk display (the Xiaomi app on the desk): what it is shown, and when to remind about charging (pure, no I/O).

The app reports its battery; this decides the ntfy reminders. Each reminder fires once per
plug/unplug cycle and re-arms only when the charging state changes, so a battery hovering at a
threshold never pushes twice. In quiet hours a reminder is held and sent at 06:00 if still true.
"""
import hmac
import json

LOW = 25          # % on battery: "plug it in"
FULL = 80         # % while charging: "unplug it"
QUIET_FROM = 23   # local hour
QUIET_UNTIL = 6
TEXT = {"low": "Carica lo schermo ({} %)", "full": "Stacca il caricatore ({} %)"}
RANK = {"urgent": 0}  # urgent first, everything else after in Home's order
GONE = 600            # seconds after the time to leave


def token_ok(header, token):
    if not token or not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer "):].encode(), token.encode())


def status(items):
    out = [{"title": i["title"], "level": i["level"]} for i in items if not i.get("resolved")]   # resolved ones stay listed 24 h for the admin page
    out.sort(key=lambda i: RANK.get(i["level"], 1))
    return {"ok": not out, "items": out}


def trip(text, now):
    """The next time to leave home, from the file that quando-esco keeps. None: nothing to leave for, or a file it didn't
    write. Whether its delays are still fresh is up to the display, which may keep an answer while the NAS is off."""
    try:
        t = json.loads(text)
        out = {k: int(t[k]) for k in ("leave", "arrive", "checked")} | {k: str(t[k])[:200] for k in ("title", "way", "live", "trouble")}
        out["strike"] = str(t.get("strike") or "")[:200]      # who is on strike at that hour: a bot older than 25/12/2026 doesn't say it
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
    return out if out["leave"] > now - GONE else None      # the bot takes it away by itself, unless it has stopped


def view(attention, weather_fresh, next_trip, now):
    return {"status": status((attention or {}).get("items") or []), "weather": weather_fresh, "trip": next_trip, "now": int(now)}


def _quiet(local):
    return local.hour >= QUIET_FROM or local.hour < QUIET_UNTIL


def _holds(kind, level, charging):
    return (level <= LOW and not charging) if kind == "low" else (level >= FULL and charging)


def battery(state, level, charging, local):
    """Record a battery report; return the reminder titles to send now."""
    last = state.get("last")
    if last is not None and last["charging"] != charging:
        # plugging in re-arms "low"; unplugging re-arms "full"
        state["armed_low" if charging else "armed_full"] = True
    state["last"] = {"level": level, "charging": charging}
    send = []
    for kind in ("low", "full"):
        if _holds(kind, level, charging) and state.get("armed_" + kind, True):
            state["armed_" + kind] = False
            if _quiet(local):
                held = state.setdefault("held", [])
                if kind not in held:
                    held.append(kind)
            else:
                send.append(TEXT[kind].format(level))
    return send


def due(state, local):
    """At or after 06:00, the held reminders whose condition still holds (with the latest level)."""
    if _quiet(local) or not state.get("held"):
        return []
    last = state.get("last") or {}
    out = [TEXT[k].format(last["level"]) for k in state["held"]
           if last and _holds(k, last["level"], last["charging"])]
    state["held"] = []
    return out


# ---- GET /api/desk/details: the detail screens (weather, NAS, network, devices) ----

def lan(arp_text, clients, ptr=None):
    """Devices the NAS talked to lately (its ARP table on eth0; every device uses AdGuard on the NAS for DNS,
    so this is close to "online now"). Names: a persistent AdGuard client (by IP or MAC), then the router's
    reverse DNS (`ptr`, domain dropped), then an automatic AdGuard client, else the IP. AdGuard runs on Docker's
    bridge network, so it sees LAN queries from the bridge gateway: its automatic names rarely match."""
    ptr = {ip: n.split(".")[0] for ip, n in (ptr or {}).items() if n}
    clients = clients or {}
    named = {}
    for c in clients.get("clients") or []:
        for i in c.get("ids") or []:
            named.setdefault(i.lower(), c.get("name") or "")
    auto = {c.get("ip"): c.get("name") for c in clients.get("auto_clients") or [] if c.get("name")}
    out = []
    for line in arp_text.splitlines()[1:]:
        f = line.split()
        if len(f) < 6 or f[2] != "0x2" or f[5] != "eth0":
            continue
        ip, mac = f[0], f[3].lower()
        out.append({"name": named.get(ip) or named.get(mac) or ptr.get(ip) or auto.get(ip) or ip, "ip": ip})
    # named devices first, alphabetically; unnamed ones (name = IP) after them, in numeric IP order
    return sorted(out, key=lambda d: (d["name"] == d["ip"], [] if d["name"] != d["ip"] else
                                      [int(x) for x in d["ip"].split(".")], d["name"].lower()))


def ptr_query(ip, qid):
    """A DNS question for the PTR record of an IPv4 address (the router names the DHCP clients it knows)."""
    labels = list(reversed(ip.split("."))) + ["in-addr", "arpa"]
    qname = b"".join(bytes([len(x)]) + x.encode() for x in labels) + b"\0"
    return qid.to_bytes(2, "big") + bytes.fromhex("0100" "0001" "0000" "0000" "0000") + qname + bytes.fromhex("000c0001")


def _dns_name(pkt, i, depth=0):
    labels = []
    while True:
        n = pkt[i]
        if n == 0:
            return ".".join(labels), i + 1
        if n & 0xC0 == 0xC0:   # compression: the rest of the name is elsewhere in the packet
            if depth > 8:
                raise ValueError("pointer loop")
            rest, _ = _dns_name(pkt, ((n & 0x3F) << 8) | pkt[i + 1], depth + 1)
            return ".".join(labels + ([rest] if rest else [])), i + 2
        labels.append(pkt[i + 1:i + 1 + n].decode("utf-8", "replace"))
        i += 1 + n


def ptr_answer(pkt):
    """A DNS reply -> (query id, name or None). Malformed -> (None, None)."""
    if len(pkt) < 12:
        return None, None
    try:
        qid, rcode = int.from_bytes(pkt[0:2], "big"), pkt[3] & 0x0F
        qd, an = int.from_bytes(pkt[4:6], "big"), int.from_bytes(pkt[6:8], "big")
        i = 12
        for _ in range(qd):
            i = _dns_name(pkt, i)[1] + 4
        if rcode or not an:
            return qid, None
        for _ in range(an):
            i = _dns_name(pkt, i)[1]
            rtype, rdlen = int.from_bytes(pkt[i:i + 2], "big"), int.from_bytes(pkt[i + 8:i + 10], "big")
            i += 10
            if rtype == 12:
                return qid, _dns_name(pkt, i)[0] or None
            i += rdlen
        return qid, None
    except (IndexError, ValueError):
        return None, None


def tailscale(online, seen):
    """Tailnet devices from Mission Control's metrics: online first, then the most recently seen."""
    out = [{"name": n, "online": bool(v), "seen": int(seen[n]) if n in seen else None} for n, v in online.items()]
    return sorted(out, key=lambda d: (not d["online"], -(d["seen"] or 0), d["name"]))


def storage(prom):
    if not prom or prom.get("free_bytes") is None:
        return None
    ratio = prom.get("free_ratio")
    smart = prom.get("smart_status") or {}
    md = (prom.get("md_active"), prom.get("md_required"))
    return {"free": int(prom["free_bytes"]), "size": int(prom["free_bytes"] / ratio) if ratio else None,
            "raid": [int(md[0]), int(md[1])] if None not in md else None,
            "smart_ok": all(v == 1 for v in smart.values()) if smart else None,
            "temps": [round(v) for _, v in sorted((prom.get("drive_temp") or {}).items())]}


def network(prom, live, netwatch):
    if prom is None and live is None and netwatch is None:
        return None
    prom, live = prom or {}, live or {}
    return {"down": prom.get("speed_last"), "median": prom.get("speed_median"), "ping": live.get("ping"),
            "rx": live.get("rx"), "tx": live.get("tx"), "netwatch": netwatch}


def details(weather, storage, network, tailscale, lan, now):
    return {"now": int(now), "weather": weather, "storage": storage, "network": network,
            "tailscale": tailscale, "lan": lan}
