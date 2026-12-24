"""The owner's Telegram bot.

It asks Telegram for new messages (long polling), so nothing on the NAS has to be reachable from outside.
Settings gives it the token from @BotFather and a link that works once: whoever opens it within 15 minutes
becomes the owner. From then on only that private chat gets answers; everybody else gets silence.

What it can say is in report.py. The one thing it can do is restart an app, and only after a second tap.
"""
import hmac
import http.client
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

API = "https://api.telegram.org"
TOKEN = re.compile(r"\d{5,15}:[A-Za-z0-9_-]{30,60}")
HOLD_S = 50              # how long Telegram keeps a question open when there is nothing new
LINK_S = 15 * 60         # how long the pairing link works
CONFIRM_S = 120          # how long "Restart?" can be answered
MORNING = range(7, 12)   # later than that it isn't a morning summary any more
TEXT_LIMIT = 4000        # Telegram refuses more than 4096 characters


class Refused(Exception):
    """Telegram doesn't accept the token (any more)."""


class Problem(Exception):
    """Telegram can't be reached or didn't like the request. `wait`: seconds it asked us to leave it alone."""

    def __init__(self, what, wait=0, temporary=True):
        super().__init__(what)
        self.wait, self.temporary = wait, temporary


def call(token, method, params=None, timeout=15):
    """One request to the Bot API. The address contains the token, so no error raised here may carry the original one."""
    req = urllib.request.Request(f"{API}/bot{token}/{method}", data=json.dumps(params or {}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())["result"]
    except urllib.error.HTTPError as e:
        code, wait = e.code, _retry_after(e)
    except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
        raise Problem(type(e).__name__) from None
    if code in (401, 404):
        raise Refused()
    raise Problem(f"Telegram answered {code}", wait, temporary=code == 429 or code >= 500)


def _retry_after(e):
    try:
        return int(json.loads(e.read())["parameters"]["retry_after"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def _button(text, data):
    return {"text": text, "callback_data": data}


def _rows(buttons, per_row):
    return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]


class Bot:
    """answers: {command: (title, function that returns the text)}. apps(): [(id, name)] that can be restarted.
    restart(id): does it and returns what to say. morning(): the text of the daily summary."""

    def __init__(self, path, answers, apps, restart, morning, call=call, log=print, now=time.time, sleep=time.sleep):
        self.path, self.answers, self.apps, self.restart, self.morning = path, answers, apps, restart, morning
        self._call, self.log, self.now, self.sleep = call, log, now, sleep
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.offset, self.asked = 0, None   # asked: (app id, until), the restart waiting for its second tap
        self.data = self._load()

    # ---------- what is remembered: token, bot name, chat, pairing code ----------
    def _load(self):
        try:
            with open(self.path) as f:
                data = json.load(f)
            return data if isinstance(data, dict) and isinstance(data.get("token"), str) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        """Written first, used after: if it can't be saved nothing changes. Only Home's user can read it."""
        part = self.path + ".part"
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            os.fchmod(f.fileno(), 0o600)   # the NAS's own access rules open new files to everyone
            json.dump(data, f)
        os.replace(part, self.path)
        self.data = data

    # ---------- Settings ----------
    def view(self):
        """For the Settings page. Never the token."""
        d = self.data
        if not d:
            return {"state": "off"}
        out = {"bot": d["bot"], "morning": d.get("morning", False)}
        if d.get("refused"):
            return {**out, "state": "refused"}
        if d.get("chat"):
            return {**out, "state": "on"}
        if self.now() > d.get("until", 0):
            return {**out, "state": "expired"}
        return {**out, "state": "waiting", "link": f"https://t.me/{d['bot']}?start={d['code']}", "until": d["until"]}

    def connect(self, token):
        """A new bot, not paired yet. Raises Refused, Problem or OSError and then changes nothing."""
        if not TOKEN.fullmatch(token):
            raise Refused()
        me = self._call(token, "getMe")
        self._call(token, "deleteWebhook", {"drop_pending_updates": True})   # nothing sent before today counts
        with self.lock:
            self._save({"token": token, "bot": me["username"], "chat": None, "morning": False, **self._new_code()})
            self.offset, self.asked = 0, None
        self.wake.set()

    def _new_code(self):
        return {"code": secrets.token_urlsafe(16), "until": self.now() + LINK_S}

    def new_link(self):
        with self.lock:
            if not self.data or self.data.get("chat"):
                return False
            self._save({**self.data, **self._new_code()})
        self.wake.set()
        return True

    def set_morning(self, on):
        with self.lock:
            if not self.data.get("chat"):
                return False
            self._save({**self.data, "morning": on})
        return True

    def remove(self):
        with self.lock:
            try:
                os.remove(self.path)
            except FileNotFoundError:
                pass
            self.data, self.asked = {}, None

    # ---------- the worker ----------
    def run(self):
        wait = 0
        while True:
            token = self.data.get("token")
            if self.view()["state"] not in ("on", "waiting"):
                self.wake.wait(60)
                self.wake.clear()
                continue
            try:
                self.poll(token)
                self.send_morning(time.localtime(self.now()))
                wait = 0
                continue
            except Refused:
                self.log("telegram: the token was refused, connect the bot again in Settings")
                with self.lock:
                    if self.data.get("token") == token:
                        self.data = {**self.data, "refused": True}   # not saved: a restart of Home tries once more
                continue
            except Problem as e:
                wait = min(max(e.wait, wait * 2, 5), 300)
                self.log(f"telegram: {e}, trying again in {wait} s")
            except Exception as e:  # noqa: BLE001 - keep the worker alive; only the type, the text might hold the token
                wait = 60
                self.log("telegram failed:", type(e).__name__)
            self.wake.wait(wait)
            self.wake.clear()

    def poll(self, token):
        params = {"offset": self.offset, "timeout": HOLD_S, "allowed_updates": ["message", "callback_query"]}
        for update in self._call(token, "getUpdates", params, timeout=HOLD_S + 15):
            with self.lock:
                if self.data.get("token") != token:   # another bot was connected meanwhile
                    return
                self.offset = update["update_id"] + 1   # before answering: a message that breaks us isn't read twice
            try:
                self.handle(update)
            except Problem as e:
                self.log("telegram: answer not sent:", e)

    def send_morning(self, local):
        day = time.strftime("%Y-%m-%d", local)
        d = self.data
        if not (d.get("chat") and d.get("morning")) or local.tm_hour not in MORNING or d.get("sent") == day:
            return
        with self.lock:
            self._save({**self.data, "sent": day})
        self.show(self._read(self.morning), self.menu())

    # ---------- messages ----------
    def handle(self, update):
        query = update.get("callback_query")
        message = (query or {}).get("message") if query else update.get("message")
        chat = (message or {}).get("chat") or {}
        if chat.get("type") != "private":
            return
        sender = ((query or message).get("from") or {}).get("id")
        if sender != chat.get("id"):
            return
        text = "" if query else (message.get("text") or "").strip()
        if not self.data.get("chat"):
            self.pair(chat["id"], text)
        elif chat["id"] != self.data["chat"]:
            return   # not the owner: not even an error
        elif query:
            self._send("answerCallbackQuery", {"callback_query_id": query["id"]})   # stops the button's spinner
            self.tapped(query.get("data") or "", message["message_id"])
        else:
            self.asked_for(text)

    def pair(self, chat, text):
        with self.lock:
            code = self.data.get("code") or ""
            if self.now() > self.data.get("until", 0) or not hmac.compare_digest(text.encode(), f"/start {code}".encode()):
                return
            self._save({k: v for k, v in self.data.items() if k not in ("code", "until")} | {"chat": chat})
        self.log("telegram: paired")
        self.show("Connected. From now on I only answer you.\n\nTap a button, or type / to see what I can do.", self.menu())
        commands = [{"command": c, "description": title} for c, (title, _) in self.answers.items()]
        commands += [{"command": "restart", "description": "Restart an app"},
                     {"command": "morning", "description": "Summary every morning: on or off"}]
        self._send("setMyCommands", {"commands": commands, "scope": {"type": "chat", "chat_id": chat}})   # strangers see none

    def menu(self):
        return _rows([_button(title, f"say:{c}") for c, (title, _) in self.answers.items()] + [_button("Restart an app", "apps")], 2)

    def answer(self, command):
        return self._read(self.answers[command][1])

    def _read(self, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - a source that is down must not leave the owner without an answer
            self.log(f"telegram: {fn.__name__} failed:", type(e).__name__)
            return "Home can't read that right now. Try again in a minute."

    def asked_for(self, text):
        word, _, rest = text.partition(" ")
        command = word.lstrip("/").partition("@")[0].lower()
        if command in self.answers:
            self.show(self.answer(command), self.menu())
        elif command == "restart":
            hit = next((a for a in self.apps() if rest and a[1].lower() == rest.strip().lower()), None)
            self.confirm(hit) if hit else self.choose()
        elif command == "morning":
            on = not self.data.get("morning", False)
            self.set_morning(on)
            self.show("Every morning at 7 you'll get a short summary. Send /morning again to stop it." if on
                      else "No more morning summaries.", self.menu())
        else:
            self.show("What would you like to know?", self.menu())

    def tapped(self, data, message_id):
        kind, _, value = data.partition(":")
        if kind == "say" and value in self.answers:
            return self.show(self.answer(value), self.menu(), message_id)
        app = next((a for a in self.apps() if a[0] == value), None)
        if kind == "ask" and app:
            return self.confirm(app, message_id)
        if kind == "do" and app:
            asked, self.asked = self.asked, None
            if asked is None or asked[0] != value or self.now() > asked[1]:
                return self.choose(message_id, "That question was too old, so nothing happened. ")
            self.show(f"Restarting {app[1]}…", None, message_id)
            return self.show(self.restart(value), self.menu(), message_id)
        if kind == "menu":
            self.asked = None
            return self.show("What would you like to know?", self.menu(), message_id)
        return self.choose(message_id)

    def choose(self, message_id=None, before=""):
        buttons = [_button(name, f"ask:{sid}") for sid, name in self.apps() if len(sid.encode()) <= 58]   # Telegram's limit is 64
        self.show(f"{before}Which app should be restarted?", _rows(buttons, 2) + [[_button("Back", "menu")]], message_id)

    def confirm(self, app, message_id=None):
        self.asked = (app[0], self.now() + CONFIRM_S)
        self.show(f"Restart {app[1]}? It will be gone for about half a minute.",
                  [[_button("Cancel", "menu"), _button("Restart", f"do:{app[0]}")]], message_id)

    # ---------- sending ----------
    def show(self, text, keyboard, message_id=None):
        """A new message, or the one whose button was tapped, rewritten."""
        body = {"chat_id": self.data.get("chat"), "text": text[:TEXT_LIMIT], "link_preview_options": {"is_disabled": True},
                "reply_markup": {"inline_keyboard": keyboard or []}}
        if message_id is None:
            return self._send("sendMessage", body)
        return self._send("editMessageText", {**body, "message_id": message_id})

    def _send(self, method, body, tries=4):
        """Tries again when the network is gone: restarting AdGuard or Caddy can take it away for a moment."""
        for left in reversed(range(tries)):
            try:
                return self._call(self.data.get("token", ""), method, body)
            except Problem as e:
                if not e.temporary:   # e.g. "message is not modified" after tapping the same button twice
                    return None
                if not left:
                    raise
                self.sleep(min(max(e.wait, 5), 60))
        return None
