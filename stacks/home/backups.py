"""When each copy of the important things last worked.

Every job leaves a mark after a success: a file whose modification time is the answer. Home only looks
at those times, never at the backups themselves.
"""
import os

DAY = 86400
# id, name, days after which it is late, and what to do then. The last one isn't a copy, but it guards all the others.
JOBS = (
    ("iphone", "iPhone", 7, "Keep it at home on the Wi-Fi in the evening, and type the PIN when it asks."),
    ("pc", "PC", 7, "Leave it on at home for a while: it copies itself within the hour."),
    ("documents", "Documents", 3, "They are copied every night at 02:30. If this stays, restart Paperless in Dockge."),
    ("disks", "Disk check", 40, "It runs by itself on the first Sunday of the month. If this stays, on the PC run scripts/nas-check.sh install"),
)


def read(places):
    """{id: time of the last success}. places: {id: path of its mark}. A job without a mark is left out."""
    out = {}
    for jid, path in places.items():
        try:
            out[jid] = os.stat(path).st_mtime
        except OSError:
            continue
    return out


def view(marks, now):
    """One row per job that ever worked, for the Backups window on Home."""
    return [{"id": jid, "name": name, "last": marks[jid], "late": now - marks[jid] > days * DAY, "how": how}
            for jid, name, days, how in JOBS if marks and jid in marks]
