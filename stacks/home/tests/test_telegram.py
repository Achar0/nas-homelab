import io
import json
import os
import stat
import sys
import tempfile
import time
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import telegram  # noqa: E402

TOKEN = "123456789:" + "A" * 35
OWNER, STRANGER = 42, 666
NOW = 1_800_000_000


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "telegram.json")
        self.sent, self.logged, self.restarted, self.slept = [], [], [], []
        self.time, self.updates, self.fail = NOW, [], {}
        self.bot = self.new_bot()

    def new_bot(self):
        def restart(sid):
            self.restarted.append(sid)
            return "AdGuard was restarted."
        return telegram.Bot(self.path, {"status": ("Status", lambda: "All well"), "dns": ("Ad blocking", self.broken)},
                            lambda: [("adguard", "AdGuard"), ("kuma", "Uptime Kuma")], restart, lambda: "Good morning.",
                            call=self.call, log=lambda *a: self.logged.append(" ".join(map(str, a))), now=lambda: self.time,
                            sleep=self.slept.append)

    def broken(self):
        raise OSError("prometheus is down")

    def call(self, token, method, params=None, timeout=15):
        errors = self.fail.get(method)
        if errors:
            raise errors.pop(0)
        if method == "getMe":
            return {"username": "sample_bot"}
        if method == "getUpdates":
            out, self.updates = self.updates, []
            return out
        self.sent.append((method, params or {}))
        return True

    def texts(self):
        return [p["text"] for m, p in self.sent if m in ("sendMessage", "editMessageText")]

    def say(self, text, who=OWNER, chat="private", at=1):
        self.bot.handle({"update_id": at, "message": {"message_id": 9, "from": {"id": who}, "chat": {"id": who, "type": chat}, "text": text}})

    def tap(self, data, who=OWNER):
        self.bot.handle({"update_id": 1, "callback_query": {"id": "q", "from": {"id": who}, "data": data,
                                                            "message": {"message_id": 9, "chat": {"id": who, "type": "private"}}}})

    def pair(self):
        self.bot.connect(TOKEN)
        self.say(f"/start {self.bot.data['code']}")
        self.sent.clear()


class Pairing(Base):
    def test_off_until_a_token_arrives(self):
        self.assertEqual(self.bot.view(), {"state": "off"})

    def test_the_link_makes_an_owner_once(self):
        self.bot.connect(TOKEN)
        view = self.bot.view()
        self.assertEqual((view["state"], view["bot"]), ("waiting", "sample_bot"))
        code = self.bot.data["code"]
        self.assertEqual(view["link"], f"https://t.me/sample_bot?start={code}")
        self.say(f"/start {code}")
        self.assertEqual(self.bot.view(), {"state": "on", "bot": "sample_bot", "morning": False})
        self.assertIn("I only answer you", self.texts()[0])
        self.assertNotIn("code", self.bot.data)
        self.say(f"/start {code}", who=STRANGER)
        self.assertEqual(self.bot.data["chat"], OWNER)

    def test_a_wrong_or_old_code_gets_no_answer(self):
        self.bot.connect(TOKEN)
        for text in ("/start", "/start x", "/start ", "/status", "", "/start é"):
            self.say(text, who=STRANGER)
        self.time += telegram.LINK_S + 1
        self.assertEqual(self.bot.view()["state"], "expired")
        self.say(f"/start {self.bot.data['code']}")
        self.assertEqual((self.texts(), self.bot.data["chat"]), ([], None))

    def test_a_new_link_replaces_the_old_one(self):
        self.bot.connect(TOKEN)
        old = self.bot.data["code"]
        self.assertTrue(self.bot.new_link())
        self.say(f"/start {old}")
        self.assertIsNone(self.bot.data["chat"])
        self.say(f"/start {self.bot.data['code']}")
        self.assertFalse(self.bot.new_link())   # it has an owner

    def test_not_in_a_group(self):
        self.bot.connect(TOKEN)
        self.say(f"/start {self.bot.data['code']}", chat="group")
        self.assertIsNone(self.bot.data["chat"])

    def test_the_file_is_private_and_survives_a_restart(self):
        self.pair()
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(self.new_bot().view()["state"], "on")

    def test_the_view_and_the_log_never_hold_the_token(self):
        self.pair()
        self.fail["sendMessage"] = [telegram.Problem("TimeoutError")] * 9
        with self.assertRaises(telegram.Problem):
            self.say("/status")
        self.assertNotIn(TOKEN, json.dumps(self.bot.view()) + "".join(self.logged))

    def test_a_bad_token_changes_nothing(self):
        self.pair()
        for bad in ("", "123:abc", TOKEN + "/../x", TOKEN + "\n"):
            with self.assertRaises(telegram.Refused):
                self.bot.connect(bad)
        self.fail["getMe"] = [telegram.Refused()]
        with self.assertRaises(telegram.Refused):
            self.bot.connect(TOKEN)
        self.assertEqual(self.bot.view()["state"], "on")

    def test_remove(self):
        self.pair()
        self.bot.remove()
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.bot.view(), {"state": "off"})
        self.say("/status")
        self.assertEqual(self.texts(), [])
        self.bot.remove()   # twice is fine


class Talking(Base):
    def setUp(self):
        super().setUp()
        self.pair()

    def test_answers_the_owner_only(self):
        self.say("/status", who=STRANGER)
        self.tap("do:adguard", who=STRANGER)
        self.assertEqual(self.sent, [])
        self.say("/status@sample_bot")
        self.assertEqual(self.texts(), ["All well"])
        self.assertEqual(self.sent[0][1]["chat_id"], OWNER)

    def test_a_tapped_button_rewrites_its_message(self):
        self.tap("say:status")
        self.assertEqual([m for m, _ in self.sent], ["answerCallbackQuery", "editMessageText"])
        self.assertEqual(self.sent[1][1]["message_id"], 9)

    def test_a_source_that_is_down_still_gets_an_answer(self):
        self.say("/dns")
        self.assertIn("can't read that", self.texts()[0])

    def test_anything_else_shows_the_menu(self):
        for text in ("hello", "/help", "", "/start"):
            self.say(text)
        self.assertEqual(self.texts(), ["What would you like to know?"] * 4)

    def test_restart_takes_two_taps(self):
        self.say("/restart")
        buttons = [b["callback_data"] for row in self.sent[-1][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(buttons, ["ask:adguard", "ask:kuma", "menu"])
        self.tap("ask:adguard")
        self.assertEqual(self.restarted, [])
        self.tap("do:adguard")
        self.assertEqual((self.restarted, self.texts()[-1]), (["adguard"], "AdGuard was restarted."))
        self.tap("do:adguard")   # the same button again
        self.assertEqual(self.restarted, ["adguard"])

    def test_restart_by_name(self):
        self.say("/restart uptime kuma")
        self.assertIn("Restart Uptime Kuma?", self.texts()[-1])
        self.assertEqual(self.restarted, [])

    def test_an_old_other_or_cancelled_question_restarts_nothing(self):
        self.tap("do:adguard")
        self.tap("ask:adguard")
        self.tap("do:kuma")
        self.tap("ask:adguard")
        self.time += telegram.CONFIRM_S + 1
        self.tap("do:adguard")
        self.tap("ask:adguard")
        self.tap("menu")
        self.tap("do:adguard")
        self.tap("ask:home")
        self.tap("do:home")
        self.assertEqual(self.restarted, [])

    def test_keeps_trying_while_the_network_comes_back(self):
        self.fail["sendMessage"] = [telegram.Problem("URLError"), telegram.Problem("Telegram answered 429", wait=7)]
        self.say("/status")
        self.assertEqual((self.slept, self.texts()), ([5, 7], ["All well"]))

    def test_an_unchanged_message_is_not_an_error(self):
        self.fail["editMessageText"] = [telegram.Problem("Telegram answered 400", temporary=False)]
        self.tap("say:status")
        self.assertEqual(self.slept, [])


class Morning(Base):
    def setUp(self):
        super().setUp()
        self.pair()

    def at(self, hour, day=1):
        self.bot.send_morning(time.struct_time((2027, 1, day, hour, 5, 0, 0, day, 0)))

    def test_once_a_day_and_only_if_asked(self):
        self.at(7)
        self.assertEqual(self.texts(), [])
        self.assertTrue(self.bot.set_morning(True))
        for hour in (6, 7, 8, 13):
            self.at(hour)
        self.at(9, day=2)
        self.at(13, day=3)   # the NAS was off all morning: too late
        self.assertEqual(self.texts(), ["Good morning."] * 2)

    def test_the_command_switches_it(self):
        self.say("/morning")
        self.assertTrue(self.bot.view()["morning"])
        self.say("/morning")
        self.assertFalse(self.bot.view()["morning"])


class Polling(Base):
    def update(self, n, text):
        return {"update_id": n, "message": {"message_id": 1, "from": {"id": OWNER}, "chat": {"id": OWNER, "type": "private"}, "text": text}}

    def test_reads_each_message_once(self):
        self.pair()
        self.updates = [self.update(7, "/status"), self.update(8, "/status")]
        self.bot.poll(TOKEN)
        self.assertEqual((self.bot.offset, len(self.texts())), (9, 2))

    def test_messages_for_a_replaced_bot_are_dropped(self):
        self.pair()
        self.updates = [self.update(7, "/status")]
        self.bot.poll("987654321:" + "B" * 35)
        self.assertEqual((self.bot.offset, self.texts()), (0, []))


class Call(unittest.TestCase):
    """The real request, with urlopen replaced."""

    def ask(self, result):
        def urlopen(req, timeout):
            self.req = req
            if isinstance(result, Exception):
                raise result
            return io.BytesIO(result)
        self.addCleanup(setattr, telegram.urllib.request, "urlopen", telegram.urllib.request.urlopen)
        telegram.urllib.request.urlopen = urlopen
        return telegram.call(TOKEN, "getMe", {"a": 1})

    def http(self, code, body=b"{}"):
        return urllib.error.HTTPError(f"https://api.telegram.org/bot{TOKEN}/getMe", code, "x", {}, io.BytesIO(body))

    def test_the_result(self):
        self.assertEqual(self.ask(b'{"ok": true, "result": {"id": 1}}'), {"id": 1})
        self.assertEqual(json.loads(self.req.data), {"a": 1})

    def test_errors_never_carry_the_address(self):
        for error in (self.http(500), self.http(401), urllib.error.URLError(f"{TOKEN}"), TimeoutError(TOKEN)):
            with self.assertRaises((telegram.Problem, telegram.Refused)) as caught:
                self.ask(error)
            e = caught.exception
            self.assertNotIn(TOKEN, str(e))
            self.assertTrue(e.__suppress_context__ or e.__context__ is None)

    def test_what_each_code_means(self):
        with self.assertRaises(telegram.Refused):
            self.ask(self.http(401))
        with self.assertRaises(telegram.Problem) as slow:
            self.ask(self.http(429, b'{"parameters": {"retry_after": 9}}'))
        self.assertEqual((slow.exception.wait, slow.exception.temporary), (9, True))
        with self.assertRaises(telegram.Problem) as wrong:
            self.ask(self.http(400))
        self.assertFalse(wrong.exception.temporary)


if __name__ == "__main__":
    unittest.main()
