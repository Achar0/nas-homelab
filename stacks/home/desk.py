"""Desk display (the Xiaomi app on the desk): what it is shown, and when to remind about charging (pure, no I/O).

The app reports its battery; this decides the ntfy reminders. Each reminder fires once per
plug/unplug cycle and re-arms only when the charging state changes, so a battery hovering at a
threshold never pushes twice. In quiet hours a reminder is held and sent at 06:00 if still true.
"""
import hmac

LOW = 25          # % on battery: "plug it in"
FULL = 80         # % while charging: "unplug it"
QUIET_FROM = 23   # local hour
QUIET_UNTIL = 6
TEXT = {"low": "Carica lo schermo ({} %)", "full": "Stacca il caricatore ({} %)"}
RANK = {"urgent": 0}  # urgent first, everything else after in Home's order


def token_ok(header, token):
    if not token or not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer "):].encode(), token.encode())


def status(items):
    out = [{"title": i["title"], "level": i["level"]} for i in items if not i.get("resolved")]   # resolved ones stay listed 24 h for the admin page
    out.sort(key=lambda i: RANK.get(i["level"], 1))
    return {"ok": not out, "items": out}


def view(attention, weather_fresh, now):
    return {"status": status((attention or {}).get("items") or []), "weather": weather_fresh, "now": int(now)}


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
