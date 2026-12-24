"""Episodes that came out and never arrived: AutoBangumi's subscriptions, compared with their feeds.

AutoBangumi remembers what it handed to qBittorrent, but not what it failed to hand over. So Home reads
the same feeds and looks for what is missing in its list. Its database is only ever read.

`state` (kept by the server in a file):
  known    {feed: [links]}  links already in the feed the first time Home saw it, never reported
  waiting  {link: {"show", "ep", "first", "feed"}}  not downloaded yet, and since when
  failing  {feed: since}    feeds AutoBangumi can't read
"""
import re
import sqlite3
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import arrivals

LATE_S = 6 * 3600           # AutoBangumi looks every 15 minutes: after this it isn't just slow
FORGET_S = 7 * 86400        # by then the owner knows, or doesn't want it


def _rows(db, query):
    db.row_factory = sqlite3.Row
    return [dict(r) for r in db.execute(query)]


def read(path):
    """The subscriptions and what was downloaded. sqlite3.Error if the database isn't there or can't be read."""
    db = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=5)
    try:
        shows = _rows(db, "SELECT id, official_title, filter, rss_link FROM bangumi WHERE NOT COALESCE(deleted, 0) AND NOT COALESCE(archived, 0)")
        feeds = _rows(db, "SELECT url, connection_status, last_checked_at FROM rssitem WHERE enabled = 1 AND aggregate = 0")
        got = _rows(db, "SELECT name, url, bangumi_id FROM torrent WHERE downloaded = 1")
    finally:
        db.close()
    out = []
    for f in feeds:
        show = next((s for s in shows if f["url"] in (s["rss_link"] or "").split(",")), None)
        if show:
            out.append({"url": f["url"], "show": show["official_title"], "filter": show["filter"] or "",
                        "failing": f["connection_status"] == "error", "checked": _when(f["last_checked_at"]),
                        "have": {_episode(t["name"]) for t in got if t["bangumi_id"] == show["id"]} - {""}})
    return {"feeds": out, "links": {t["url"] for t in got}}


def _when(text):
    try:
        t = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def items(xml):
    """[(title, link of the download)] of a feed. ValueError if it isn't one."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise ValueError(f"not a feed: {e}") from None
    out = []
    for it in root.iter("item"):
        enclosure = it.find("enclosure")
        link = enclosure.get("url") if enclosure is not None else None
        if link:
            out.append(((it.findtext("title") or "").strip(), link))
    return out


def unwanted(title, rule):
    """The show's own filter, read as AutoBangumi does: patterns separated by commas, any of them is enough."""
    if not rule:
        return False
    pattern = rule.replace(",", "|")
    try:
        return bool(re.search(pattern, title, re.IGNORECASE))
    except re.error:
        return bool(re.search(re.escape(pattern), title, re.IGNORECASE))


def _episode(title):
    return arrivals.show_episode(title, "")[1]


def check(subs, fetch, state, now, log=lambda *a: None):
    """Changes `state` and returns what the alerts need. Without `fetch` only AutoBangumi's list is looked at again."""
    known, waiting, failing = (state.setdefault(k, {}) for k in ("known", "waiting", "failing"))
    urls = {f["url"] for f in subs["feeds"]}
    for gone in [u for u in known if u not in urls]:   # unsubscribed
        del known[gone]
    for link in [k for k, w in waiting.items() if w["feed"] not in urls]:
        del waiting[link]
    for f in subs["feeds"]:
        _look(f, subs["links"], fetch, known, waiting, now, log)
    for url in [u for u in failing if u not in {f["url"] for f in subs["feeds"] if f["failing"]}]:
        del failing[url]
    for f in subs["feeds"]:
        if f["failing"]:
            failing.setdefault(f["url"], now)
    checked = [f["checked"] for f in subs["feeds"] if f["checked"]]
    return {"missing": _late(waiting, now), "looked": max(checked, default=None),
            "failing": sorted({urllib.parse.urlsplit(u).hostname or u for u, since in failing.items() if now - since > LATE_S})}


def _look(f, links, fetch, known, waiting, now, log):
    url, found = f["url"], None
    try:
        found = fetch and {link: title for title, link in items(fetch(url)) if not unwanted(title, f["filter"])}
    except (OSError, ValueError) as e:
        log("episode feed unreadable:", type(e).__name__)   # what was waiting keeps waiting
    if found is not None:
        if url not in known:   # first look: what is missing today may be missing on purpose
            known[url] = list(found)
        known[url] = [link for link in known[url] if link in found]
        for link, title in found.items():
            if link not in known[url]:
                waiting.setdefault(link, {"show": f["show"], "ep": _episode(title), "first": now, "feed": url})
    for link, w in list(waiting.items()):
        if w["feed"] == url and (link in links or w["ep"] in f["have"]   # another version of the episode is fine
                                 or (found is not None and link not in found)):
            del waiting[link]


def _late(waiting, now):
    """One line per episode, however many versions of it are in the feed."""
    late = {}
    for w in waiting.values():
        if LATE_S < now - w["first"] < FORGET_S:
            name = f"{w['show']} {w['ep']}".strip()
            late[name] = min(w["first"], late.get(name, w["first"]))
    return [{"name": name, "since": since} for name, since in sorted(late.items(), key=lambda x: x[1])]
