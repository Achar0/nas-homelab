"""What the Telegram bot says (telegram.py): the numbers Home already has, as a few short lines. Pure functions.

Telegram's servers can read these messages: no addresses of the NAS and no document names go in here.
"""
import time

DOWN, UP, UNSURE = "🔴", "🟢", "⚪️"
SOURCES = {"netwatch": "connections", "kuma": "whether the apps answer", "prom": "disks and memory", "restarts": "restarts"}


def ago(t, now):
    if not t:
        return "never"
    s = max(0, now - t)
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{int(s / 60)} min ago"
    if s < 2 * 86400:
        return f"{int(s / 3600)} h ago"
    return f"{int(s / 86400)} days ago"


def _mbps(v):
    return "—" if v is None else f"{round(v / 1e6)} Mb/s"


def _lines(*lines):
    return "\n".join(x for x in lines if x is not None)


def headline(attention):
    """The first lines of the status: all well, or what isn't."""
    items = [i for i in attention["items"] if not i["resolved"]]
    unsure = [SOURCES.get(s, s) for s in attention["sources_down"]]
    out = []
    if items:
        out.append(f"{DOWN} {'1 thing needs' if len(items) == 1 else f'{len(items)} things need'} attention")
        out += [f"\n{i['title']}\n{i['detail']}" for i in items]
    elif not unsure:
        out.append(f"{UP} Everything is working")
    if unsure:
        out.append(f"{UNSURE} Home can't check {', '.join(unsure)} right now")
    return "\n".join(out)


WORK = {"check": "Checking the disks", "repair": "Syncing the disks", "resync": "Syncing the disks",
        "recover": "Rebuilding the RAID", "reshape": "Rebuilding the RAID"}


def disks(work, now):
    """Why the disks have been noisy for hours, and until when. None if nothing keeps them busy."""
    if not work:
        return None
    text, ends = WORK[work["work"]], work["ends"]
    if ends is None:
        return text
    if ends - now < 900:
        return f"{text}, almost done"
    ends = round(ends / 1800) * 1800   # to the half hour: it is an estimate
    return f"{text} until about {time.strftime('%H:%M' if ends - now < 20 * 3600 else '%H:%M on %A', time.localtime(ends))}"


def status(attention, prom, cpu, updates, now):
    p = prom or {}
    work = p.get("raid_work")
    temps = [f"{round(t)} °C" for _, t in sorted((p.get("drive_temp") or {}).items()) if t is not None]
    return _lines(
        headline(attention), "",
        f"{disks(work, now)} ({int(work['done'] * 100)}% done). You can hear them, and the NAS is a bit slower.\n" if work else None,
        f"Free space: {p['free_bytes'] / 1e12:.1f} TB ({round(p['free_ratio'] * 100)}%)" if p.get("free_bytes") and p.get("free_ratio") else None,
        f"Memory: {round(p['mem_free_pct'])}% free" if p.get("mem_free_pct") is not None else None,
        f"Processor: {round(cpu)}% busy" if cpu is not None else None,
        f"Disks: {', '.join(temps)}" if temps else None,
        f"Updates: {updates} {'app has' if updates == 1 else 'apps have'} a newer version" if updates else None).strip()


def services(rows, broken, down):
    """rows: [(name, container, running)]. broken: {container: why}. down: monitor names that Uptime Kuma says don't answer."""
    said = {"stopped": "stopped", "unhealthy": "not working properly"}
    out = []
    for name, container, running in rows:
        why = said.get(broken.get(container)) or (None if running else "stopped")
        if not why and any(name.lower() in d.lower() for d in down):
            why = "not answering"
        out.append((name, why))
    bad = [x for x in out if x[1]]
    first = f"{UP} All {len(out)} apps are running" if not bad else f"{DOWN} {len(bad)} of {len(out)} apps {'has' if len(bad) == 1 else 'have'} a problem"
    return _lines(first, "", *(f"{DOWN if why else UP} {name}{f': {why}' if why else ''}" for name, why in sorted(out, key=lambda x: not x[1])))


def speed(down, up, ping, usual, at, now):
    if down is None:
        return "No speed test in the last day."
    return _lines(f"Download {_mbps(down)}", f"Upload {_mbps(up)}", f"Ping {round(ping)} ms" if ping is not None else None, "",
                  f"Tested {ago(at, now)}" if at else None, f"Usually {_mbps(usual)}" if usual else None)


def net(summary):
    flagged = summary["flagged_24h"]
    return _lines(f"{summary['live_internet']} connections with the internet right now",
                  f"{summary['internet_24h']:,} different addresses in the last 24 h",
                  "Mostly " + ", ".join(c for c, _ in summary["countries"][:3]) if summary["countries"] else None, "",
                  f"{flagged} on a list of suspicious addresses. Netwatch shows which." if flagged else f"{UP} None of them suspicious")


def dns(queries, blocked, latency, top):
    if not queries:
        return "AdGuard has nothing to show."
    return _lines(f"{100 * (blocked or 0) / queries:.0f}% of the lookups were ads or trackers, and were blocked", "",
                  f"{int(blocked or 0):,} of {int(queries):,} in the last 24 h",
                  f"Average answer: {round(latency * 1000)} ms" if latency is not None else None,
                  f"Blocked the most: {top}" if top else None)


def torrents(arrivals, now):
    out = []
    for d in arrivals["downloading"]:
        state = "paused" if d["paused"] else "nobody is sending it" if d["stalled"] else f"{round(d['eta'] / 60)} min left" if d["eta"] else "downloading"
        out.append(f"⬇️ {d['show']} {d['ep']}".rstrip() + f": {int(d['progress'] * 100)}%, {state}")
    if not out:
        out.append("Nothing is downloading")
    new = [f"• {a['show']} {a['ep']}".rstrip() + f", {ago(a['at'], now)}" for a in arrivals["arrived"]]
    return _lines(*out, *(["", "Arrived in the last two days"] + new if new else []))


def backups(rows, now):
    if not rows:
        return "No backup has run yet."
    return _lines(*(f"{DOWN if r['late'] else UP} {r['name']}: {ago(r['last'], now)}" + (f"\n{r['how']}" if r["late"] else "") for r in rows))


def morning(attention, arrivals, weather, now, prom=None):
    """Short on purpose: the weather, what is wrong, why the disks are noisy, and the episodes that came overnight."""
    w = weather and weather["now"]
    new = [f"{a['show']} {a['ep']}".rstrip() for a in arrivals["arrived"] if now - a["at"] < 86400]
    return _lines("Good morning.", "", f"{w['temp']} °C, {w['en'].lower()}. {weather['tip']['en']}" if w else None, headline(attention),
                  disks((prom or {}).get("raid_work"), now),
                  f"New: {', '.join(new[:5])}{f' and {len(new) - 5} more' if len(new) > 5 else ''}" if new else None)
