"""Who can reach what on Home: the spec's route table, against a real server."""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["NTFY_URL"] = ""
import auth  # noqa: E402
import server  # noqa: E402
import passkeys  # noqa: E402
from tests.test_passkeys import Authenticator  # noqa: E402

KEY = "k" * 64
HOST = "127.0.0.1"
PW = "correct horse"
PW_HASH = auth.hash_password(PW)


AUTH_FILE = os.path.join(tempfile.mkdtemp(), "auth.json")


def write_auth(pw_hash, key):
    os.environ["ADMIN_AUTH_FILE"] = AUTH_FILE
    with open(AUTH_FILE, "w") as f:
        json.dump({"hash": pw_hash, "key": key}, f)


def remove_auth():
    os.environ["ADMIN_AUTH_FILE"] = AUTH_FILE
    if os.path.exists(AUTH_FILE):
        os.remove(AUTH_FILE)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        write_auth(PW_HASH, KEY)
        cls.httpd = server.make_server(0)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        remove_auth()

    def setUp(self):
        server.THROTTLE.reset(HOST)

    def call(self, path, method="GET", cookie=None, body=None, headers=None):
        c = http.client.HTTPConnection(HOST, self.port, timeout=10)
        headers = {**({"Cookie": cookie} if cookie else {}), **(headers or {})}
        if body is not None:
            headers["Content-Type"] = "application/json"
        c.request(method, path, body=body, headers=headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict(r.getheaders()), data

    def cookie(self, expires=None):
        return f"nas_admin={auth.make_token(KEY, expires or time.time() + 60)}"

    def login(self, pw=PW, remember=True, next_url=None):
        return self.call("/api/login", "POST", body=json.dumps({"pw": pw, "remember": remember, "next": next_url}))


class HttpsGate(Base):
    """NAS_TS_NAME set: plain HTTP from the network is redirected or refused."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ["NAS_TS_NAME"] = "nas.example.ts.net"

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("NAS_TS_NAME", None)
        super().tearDownClass()

    def network(self):
        """The test client is on loopback: pretend it comes from the network."""
        real = auth.LOOPBACK
        auth.LOOPBACK = set()
        self.addCleanup(setattr, auth, "LOOPBACK", real)

    def test_pages_redirect_to_https(self):
        self.network()
        status, headers, _ = self.call("/admin/settings?tab=account")
        self.assertEqual((status, headers["Location"]), (301, "https://nas.example.ts.net:3443/admin/settings?tab=account"))

    def test_login_over_http_is_refused(self):
        self.network()
        self.assertEqual(self.call("/api/login", "POST", body=json.dumps({"pw": PW}))[0], 403)

    def test_tv_and_playlist_stay_on_http(self):
        self.network()
        for path in ("/tv", "/tv/tv.js", "/tv?demo=urgent", "/api/public/tv", "/api/news?topic=all", "/iptv.m3u"):
            self.assertNotIn(self.call(path)[0], (301, 403), path)

    def test_opened_news_is_not_an_exception(self):
        self.network()
        self.assertEqual(self.call("/api/news?topic=opened")[0], 403)

    def test_spoofed_proxy_header_from_the_network_is_still_redirected(self):
        self.network()
        self.assertEqual(self.call("/admin/", headers={"X-Forwarded-Proto": "https"})[0], 301)

    def test_internal_layout_refuses_requests_through_caddy(self):   # real loopback
        via = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "192.168.1.20"}
        self.assertEqual(self.call("/api/internal/layout", headers=via)[0], 401)
        self.assertEqual(self.call("/api/internal/layout")[0], 200)

    def test_http_exceptions_are_get_only_and_have_no_dot_dot(self):
        self.network()
        self.assertEqual(self.call("/tv", "POST", body="{}")[0], 403)
        self.assertEqual(self.call("/tv/../admin/")[0], 301)
        self.assertEqual(self.call("/tv/%2E%2e/admin/")[0], 301)

    def test_without_a_name_nothing_changes(self):
        self.network()
        os.environ["NAS_TS_NAME"] = ""
        self.assertEqual(self.call("/admin/")[0], 302)


TS = "nas.example.ts.net"
CADDY = {"X-Forwarded-Proto": "https", "Host": f"{TS}:3443"}


class PasskeyRoutes(Base):
    """The passkey API, called the way Caddy does (from 127.0.0.1 with X-Forwarded-*)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ["NAS_TS_NAME"] = TS

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("NAS_TS_NAME", None)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.saved = server.PASSKEYS, server.CHALLENGES
        server.PASSKEYS = passkeys.Store(os.path.join(tempfile.mkdtemp(), "passkeys.json"))
        server.CHALLENGES = passkeys.Challenges()
        self.addCleanup(lambda: setattr(server, "PASSKEYS", self.saved[0]))
        self.addCleanup(lambda: setattr(server, "CHALLENGES", self.saved[1]))
        self.key = Authenticator(TS, f"https://{TS}:3443")

    def proxied(self, path, method="POST", body=None, cookie=None, ip="203.0.113.7"):
        body = {} if body is None and method == "POST" else body
        return self.call(path, method, cookie=cookie, headers={**CADDY, "X-Forwarded-For": ip},
                         body=None if body is None else json.dumps(body))

    def answer(self, path, method="POST", **kw):
        status, headers, data = self.proxied(path, method, **kw)
        return status, headers, json.loads(data)

    def register(self, name="Laptop"):
        _, _, opts = self.answer("/api/passkeys/options", cookie=self.cookie())
        cdj, att = self.key.register(opts["publicKey"]["challenge"])
        return self.answer("/api/passkeys", cookie=self.cookie(), body={
            "name": name, "clientDataJSON": passkeys.b64url(cdj), "attestationObject": passkeys.b64url(att)})

    def login_body(self, challenge=None, spoil=None, **extra):
        if challenge is None:
            challenge = self.answer("/api/passkey/login/options")[2]["publicKey"]["challenge"]
        cred_id, cdj, ad, sig = self.key.login(challenge, spoil=spoil)
        return {"id": cred_id, "clientDataJSON": passkeys.b64url(cdj), "authenticatorData": passkeys.b64url(ad),
                "signature": passkeys.b64url(sig), **extra}

    def test_endpoints_are_404_without_a_name_or_not_through_caddy(self):
        self.assertEqual(self.call("/api/passkey/login/options", "POST", body="{}")[0], 404)   # not through Caddy
        self.assertEqual(self.call("/api/passkeys", cookie=self.cookie())[0], 404)
        os.environ["NAS_TS_NAME"] = ""
        self.addCleanup(os.environ.__setitem__, "NAS_TS_NAME", TS)
        for method, path in (("POST", "/api/passkey/login/options"), ("POST", "/api/passkey/login"),
                             ("GET", "/api/passkeys"), ("POST", "/api/passkeys/options"),
                             ("POST", "/api/passkeys"), ("POST", "/api/passkeys/x/remove")):
            self.assertEqual(self.proxied(path, method, cookie=self.cookie())[0], 404, path)

    def test_register_then_sign_in_sets_the_cookie(self):
        status, _, data = self.register()
        self.assertEqual((status, data), (200, {"ok": True}))
        body = self.login_body(remember=True)
        status, headers, data = self.answer("/api/passkey/login", body=body)
        self.assertEqual((status, data), (200, {"ok": True, "next": "/admin/"}))
        self.assertIn("nas_admin=", headers["Set-Cookie"])
        self.assertIn("; Secure", headers["Set-Cookie"])

    def test_register_says_what_the_user_can_fix(self):
        for name in ("", "x" * 41, "bad\x07name"):
            status, _, data = self.register(name)
            self.assertEqual((status, data), (400, {"error": "Use a name of 1 to 40 characters."}), repr(name))
        self.assertEqual(self.register()[0], 200)
        status, _, data = self.register()   # same authenticator again
        self.assertEqual((status, data), (400, {"error": "This passkey is already added."}))

    def test_register_refuses_a_21st_passkey(self):
        for i in range(passkeys.MAX_PASSKEYS):
            server.PASSKEYS.add({"id": f"id{i}", "public_key": "", "sign_count": 0}, f"Key {i}", 1.0)
        status, _, data = self.register()
        self.assertEqual((status, data), (400, {"error": "You already have 20 passkeys. Remove one first."}))

    def test_register_needs_login(self):
        self.assertEqual(self.proxied("/api/passkeys/options")[0], 401)
        self.assertEqual(self.proxied("/api/passkeys", body={})[0], 401)
        self.assertEqual(self.proxied("/api/passkeys", "GET")[0], 401)
        self.assertEqual(self.proxied("/api/passkeys/x/remove")[0], 401)

    def test_wrong_signature_counts_against_the_throttle(self):
        self.register()
        for _ in range(5):
            status, _, data = self.answer("/api/passkey/login", body=self.login_body(spoil="bad_signature"))
            self.assertEqual((status, data), (401, {"error": "wrong"}))
        status, _, data = self.answer("/api/passkey/login", body=self.login_body())
        self.assertEqual((status, data["error"]), (429, "wait"))

    def test_malformed_fields_are_401_on_login_and_400_on_register(self):
        for body in ({"id": 5}, {"id": "x", "clientDataJSON": "!!", "authenticatorData": "", "signature": ""}):
            status, _, data = self.answer("/api/passkey/login", body=body)
            self.assertEqual((status, data), (401, {"error": "wrong"}))
        status, _, data = self.answer("/api/passkeys", cookie=self.cookie(), body={"name": "x", "clientDataJSON": "!!!", "attestationObject": ""})
        self.assertEqual((status, data), (400, {"error": "bad request"}))

    def test_throttle_is_per_forwarded_client(self):
        for _ in range(5):
            self.assertEqual(self.proxied("/api/login", body={"pw": "nope"}, ip="198.51.100.1")[0], 401)
        self.assertEqual(self.proxied("/api/login", body={"pw": "nope"}, ip="198.51.100.1")[0], 429)
        self.assertEqual(self.proxied("/api/login", body={"pw": "nope"}, ip="198.51.100.2")[0], 401)
        # a client-supplied first entry doesn't help: the last one (Caddy's) counts
        spoofed = self.call("/api/login", "POST", body=json.dumps({"pw": "nope"}),
                            headers={**CADDY, "X-Forwarded-For": "1.2.3.4, 198.51.100.1"})
        self.assertEqual(spoofed[0], 429)

    def test_list_and_remove(self):
        self.register("Laptop")
        status, _, data = self.answer("/api/passkeys", "GET", cookie=self.cookie())
        self.assertEqual(status, 200)
        [item] = data["passkeys"]
        self.assertEqual((item["id"], item["name"], item["last_used"]), (self.key.cred_id, "Laptop", None))
        self.assertEqual(set(item), {"id", "name", "created", "last_used"})
        self.assertEqual(self.proxied(f"/api/passkeys/{item['id']}/remove", cookie=self.cookie())[0], 200)
        self.assertEqual(self.proxied(f"/api/passkeys/{item['id']}/remove", cookie=self.cookie())[0], 404)
        self.assertEqual(self.answer("/api/passkeys", "GET", cookie=self.cookie())[2], {"passkeys": []})

    def test_challenge_from_registration_cannot_sign_in(self):
        _, _, opts = self.answer("/api/passkeys/options", cookie=self.cookie())
        cdj, att = self.key.register(opts["publicKey"]["challenge"])
        self.answer("/api/passkeys", cookie=self.cookie(), body={
            "name": "A", "clientDataJSON": passkeys.b64url(cdj), "attestationObject": passkeys.b64url(att)})
        _, _, opts = self.answer("/api/passkeys/options", cookie=self.cookie())
        status, _, _ = self.answer("/api/passkey/login", body=self.login_body(challenge=opts["publicKey"]["challenge"]))
        self.assertEqual(status, 401)

    def test_next_is_filtered_by_safe_next(self):
        self.register()
        body = self.login_body(next="https://evil.example/")
        self.assertEqual(self.answer("/api/passkey/login", body=body)[2]["next"], "/admin/")

    def test_form_posts_and_other_sites_are_refused(self):
        c = http.client.HTTPConnection(HOST, self.port, timeout=10)
        c.request("POST", "/api/passkey/login/options", body="{}", headers={**CADDY, "Content-Type": "text/plain"})
        self.assertEqual(c.getresponse().status, 415)
        c.close()
        other = self.call("/api/passkey/login/options", "POST", body="{}",
                          headers={**CADDY, "Origin": "https://nas.example.ts.net:8843"})
        self.assertEqual(other[0], 403)


class GuestRoutes(Base):
    def test_landing_page_has_no_dock(self):
        status, _, data = self.call("/")
        self.assertEqual(status, 200)
        self.assertNotIn(b"dock", data)
        self.assertNotIn(b"app.js", data)

    def test_owner_page_redirects_to_login_in_every_disguise(self):
        for path in ("/admin/", "/admin", "/admin/index.html", "/admin/app.js", "/%61dmin/app.js", "//admin/app.js",
                     "/x/../admin/app.js", "/admin/./app.js", "/admin%2Fapp.js"):
            status, headers, data = self.call(path)
            self.assertEqual(status, 302, path)
            self.assertIn("/?login=1&next=", headers["Location"], path)
            self.assertEqual(data, b"", path)

    def test_head_is_locked_too(self):
        for path in ("/admin/app.js", "/%61dmin/app.js"):
            self.assertEqual(self.call(path, "HEAD")[0], 302, path)

    def test_old_paths_no_longer_serve_the_owner_page(self):
        self.assertEqual(self.call("/app.js")[0], 404)

    def test_admin_apis_refuse(self):
        for path in ("/api/attention", "/api/attention?demo=urgent", "/api/arrivals", "/api/prom/query?query=up",
                     "/api/news?topic=opened", "/api/news?topic=all&topic=opened"):
            status, _, _ = self.call(path)
            self.assertEqual(status, 401, path)

    def test_admin_writes_refuse(self):
        for path in ("/api/attention/x/ack", "/api/attention/x/dismiss", "/api/news/x/open"):
            self.assertEqual(self.call(path, "POST")[0], 401, path)

    def test_news_is_public_without_feed_errors(self):
        server.LATEST["news_errors"] = ["http://private.example failed"]
        status, _, data = self.call("/api/news?topic=all")
        self.assertEqual(status, 200)
        self.assertNotIn("errors", json.loads(data))
        self.assertNotIn(b"private.example", data)

    def test_summary_contains_nothing_technical(self):
        now = time.time()
        server.LATEST["inputs"] = {
            "kuma": {"AdGuard": 1}, "restarts": {},
            "netwatch": {"items": [{"ip": "203.0.113.7", "flag": ["bad"], "scope": "internet", "dir": "in", "live": True, "last": now}]},
            "prom": {"md_active": 2, "md_required": 2, "smart_status": {"sda": 1}, "drive_temp": {"sda": 35}, "free_ratio": 0.5, "free_bytes": 3.2e12, "speed_last": 9e8, "speed_median": 9e8}}
        server.LATEST["inputs_at"] = now
        server.LATEST["arrivals"] = {"arrived": [{"show": "Some.Movie.2024", "ep": "", "at": now, "known": False},
                                                 {"show": "Example Show", "ep": "E05", "at": now, "known": True}],
                                     "downloading": []}
        status, _, data = self.call("/api/public/summary")
        self.assertEqual(status, 200)
        d = json.loads(data)
        self.assertEqual(d["status"]["title"], "Everything is working")
        self.assertEqual((d["free_bytes"], d["internet_bps"], d["downloads"]["other"]), (3.2e12, 9e8, 1))
        self.assertEqual(d["downloads"]["arrived"][0]["show"], "Example Show")
        self.assertNotIn(b"203.0.113.7", data)
        self.assertNotIn(b"Some.Movie", data)

    def test_summary_demo_overrides_only_the_status(self):
        d = json.loads(self.call("/api/public/summary?demo=slow")[2])
        self.assertEqual(d["status"]["title"], "Internet is slow right now")
        self.assertEqual(self.call("/api/public/summary?demo=nope")[0], 200)

    def test_iptv_playlist_is_public(self):
        self.addCleanup(server.LATEST.__setitem__, "iptv", server.LATEST["iptv"])
        server.LATEST["iptv"] = {**server.LATEST["iptv"], "playlist": "#EXTM3U\n#EXTINF:-1,A\nhttp://a/1\n"}
        status, _, data = self.call("/iptv.m3u")
        self.assertEqual((status, data), (200, b"#EXTM3U\n#EXTINF:-1,A\nhttp://a/1\n"))

    def test_iptv_playlist_before_the_first_check(self):
        self.addCleanup(server.LATEST.__setitem__, "iptv", server.LATEST["iptv"])
        server.LATEST["iptv"] = {**server.LATEST["iptv"], "playlist": ""}
        self.assertEqual(self.call("/iptv.m3u")[0], 404)

    def test_iptv_status_needs_the_login(self):
        self.assertIn(self.call("/api/iptv")[0], (302, 401))

    def test_tv_page_is_public(self):
        status, _, data = self.call("/tv")
        self.assertEqual(status, 200)
        self.assertIn(b'lang="zh-CN"', data)

    def test_tv_data_contains_nothing_technical(self):
        now = time.time()
        server.LATEST["inputs"] = {
            "kuma": {"AdGuard": 1}, "restarts": {},
            "netwatch": {"items": [{"ip": "203.0.113.7", "flag": ["bad"], "scope": "internet", "dir": "in", "live": True, "last": now}]},
            "prom": {"md_active": 2, "md_required": 2, "smart_status": {"sda": 1}, "drive_temp": {"sda": 35}, "free_ratio": 0.5, "free_bytes": 3.2e12, "speed_last": 9e8, "speed_median": 9e8}}
        server.LATEST["inputs_at"] = now
        server.LATEST["arrivals"] = {"arrived": [{"show": "Some.Movie.2024", "ep": "", "at": now, "known": False},
                                                 {"show": "Example Show", "ep": "E05", "at": now, "known": True}],
                                     "downloading": []}
        status, _, data = self.call("/api/public/tv")
        self.assertEqual(status, 200)
        self.assertIn(b"Example Show", json.dumps(json.loads(data)).encode())
        for secret in (b"203.0.113.7", b"Some.Movie", b"free_bytes", b"internet_bps"):
            self.assertNotIn(secret, data)

    def test_tv_data_at_first_boot(self):
        saved = {k: server.LATEST[k] for k in ("inputs", "inputs_at", "arrivals", "weather")}
        self.addCleanup(server.LATEST.update, saved)
        server.LATEST.update(inputs=None, inputs_at=0, arrivals={"arrived": [], "downloading": []}, weather=None)
        d = json.loads(self.call("/api/public/tv")[2])
        self.assertEqual((d["status"], d["weather"], d["episodes"]), (None, None, []))

    def test_tv_demo_overrides_only_the_status(self):
        self.assertEqual(json.loads(self.call("/api/public/tv?demo=slow")[2])["status"]["zh"], "网络有点慢")
        self.assertIsNone(json.loads(self.call("/api/public/tv?demo=unknown")[2])["status"])
        self.assertEqual(self.call("/api/public/tv?demo=nope")[0], 200)


class OneLogin(Base):
    """/api/internal/check: what Caddy asks before letting anyone into another app."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ["NAS_TS_NAME"] = TS

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("NAS_TS_NAME", None)
        super().tearDownClass()

    def ask(self, uri="/", cookie=None, method="GET", accept="text/html,*/*", **more):
        return self.call("/api/internal/check", cookie=cookie, headers={
            "X-Forwarded-Proto": "https", "X-Forwarded-For": "100.64.0.9", "Host": f"{TS}:8883",
            "X-Forwarded-Method": method, "X-Forwarded-Uri": uri, "Accept": accept, **more})

    def test_the_owner_goes_through(self):
        status, _, body = self.ask(cookie=self.cookie())
        self.assertEqual((status, body), (204, b""))

    def test_a_page_leads_to_the_login_and_back(self):
        status, headers, _ = self.ask("/torrents?a=1&b=2")
        self.assertEqual(status, 302)
        login = urllib.parse.urlsplit(headers["Location"])
        self.assertEqual(login.netloc, f"{TS}:3443")
        there = urllib.parse.parse_qs(login.query)["next"][0]
        self.assertEqual(there, f"https://{TS}:8883/torrents?a=1&b=2")
        self.assertEqual(json.loads(self.login(next_url=there)[2])["next"], there)

    def test_data_changes_and_sockets_are_just_refused(self):
        self.assertEqual(self.ask(accept="application/json")[0], 401)
        self.assertEqual(self.ask(method="POST")[0], 401)
        self.assertEqual(self.ask(cookie=self.cookie(expires=time.time() - 1), accept="*/*")[0], 401)

    def test_a_page_of_another_app_cannot_use_the_session(self):
        for origin in (f"https://{TS}:7893", "https://evil.example", "null"):
            self.assertEqual(self.ask(cookie=self.cookie(), method="POST", Origin=origin)[0], 403, origin)
        self.assertEqual(self.ask(cookie=self.cookie(), method="POST", Origin=f"https://{TS}:8883")[0], 204)

    def test_only_caddy_can_ask(self):
        self.assertEqual(self.call("/api/internal/check", cookie=self.cookie())[0], 404)


class AppRestart(Base):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.addCleanup(setattr, server.docker, "restart", server.docker.restart)
        server.docker.restart = self.asked.append

    def post(self, sid, **kw):
        return self.call(f"/api/apps/{sid}/restart", "POST", **{"cookie": self.cookie(), "body": "{}", **kw})

    def test_restarts_the_container_of_that_app(self):
        self.assertEqual(self.post("adguard")[0], 200)
        self.assertEqual(self.asked, ["adguardhome-8080"])

    def test_needs_the_login_json_and_our_own_page(self):
        self.assertEqual(self.post("adguard", cookie=None)[0], 401)
        self.assertEqual(self.post("adguard", body=None)[0], 415)
        self.assertEqual(self.post("adguard", headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.asked, [])

    def test_not_home_itself_nor_what_has_no_container(self):
        for sid in ("home", "ugos", "nothing", "dockerproxy"):
            self.assertEqual(self.post(sid)[0], 404, sid)
        self.assertEqual(self.asked, [])

    def test_docker_refusing_is_said_plainly(self):
        def refuse(name):
            raise OSError("Docker answered 500")
        server.docker.restart = refuse
        status, _, body = self.post("adguard")
        self.assertEqual((status, json.loads(body)["error"]), (502, "AdGuard couldn't be restarted. Try from Dockge."))


class TelegramRoutes(Base):
    TOKEN = "123456789:" + "A" * 35

    def setUp(self):
        super().setUp()
        self.addCleanup(server.BOT.remove)
        self.addCleanup(setattr, server.BOT, "_call", server.BOT._call)
        server.BOT._call = lambda token, method, params=None, timeout=15: {"username": "sample_bot"}

    def post(self, what, body, **kw):
        return self.call(f"/api/telegram/{what}", "POST", **{"cookie": self.cookie(), "body": json.dumps(body), **kw})

    def view(self):
        return json.loads(self.call("/api/telegram", cookie=self.cookie())[2])

    def test_needs_the_login_json_and_our_own_page(self):
        self.assertEqual(self.call("/api/telegram")[0], 401)
        self.assertEqual(self.post("connect", {"token": self.TOKEN}, cookie=None)[0], 401)
        self.assertEqual(self.post("connect", {"token": self.TOKEN}, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.call("/api/telegram/remove", "POST", cookie=self.cookie())[0], 415)
        self.assertEqual(self.view(), {"state": "off"})

    def test_connect_link_and_remove(self):
        self.assertEqual(self.post("connect", {"token": f" {self.TOKEN} "})[0], 200)
        view = self.view()
        self.assertEqual(view["state"], "waiting")
        self.assertNotIn(self.TOKEN, json.dumps(view))
        self.assertEqual(self.post("link", {})[0], 200)
        self.assertNotEqual(self.view()["link"], view["link"])
        self.assertEqual(self.post("morning", {"on": True})[0], 404)   # no owner yet
        self.assertEqual(self.post("remove", {})[0], 200)
        self.assertEqual(self.view(), {"state": "off"})

    def test_mistakes_are_said_plainly(self):
        self.assertEqual(self.post("connect", {"token": "hello"})[0], 400)
        self.assertEqual(self.post("connect", {"token": 5})[0], 400)
        self.assertEqual(self.post("nothing", {})[0], 400)

        def offline(*a, **kw):
            raise server.telegram.Problem("URLError")
        server.BOT._call = offline
        status, _, body = self.post("connect", {"token": self.TOKEN})
        self.assertEqual((status, json.loads(body)["error"]), (502, "Couldn't reach Telegram. Try again in a minute."))

    def test_the_bot_can_restart_every_app_but_home(self):
        ids = [sid for sid, _ in server.restartable_apps()]
        self.assertIn("adguard", ids)
        self.assertNotIn("home", ids)
        self.assertNotIn("ugos", ids)   # not a container


class BackupsAndUpdates(Base):
    def setUp(self):
        super().setUp()
        for key in ("updates", "inputs", "attention"):
            self.addCleanup(server.LATEST.__setitem__, key, server.LATEST[key])
        self.addCleanup(server.BACKUP_MARKS.update, dict(server.BACKUP_MARKS))

    def test_need_the_login(self):
        for path in ("/api/backups", "/api/updates"):
            self.assertEqual(self.call(path)[0], 401)

    def test_backups(self):
        fd, path = tempfile.mkstemp()
        os.close(fd)
        self.addCleanup(os.remove, path)
        server.BACKUP_MARKS["pc"] = path
        rows = json.loads(self.call("/api/backups", cookie=self.cookie())[2])["items"]
        self.assertEqual([(r["name"], r["late"]) for r in rows], [("PC", False)])

    def test_an_app_updated_since_the_check_leaves_the_list(self):
        item = {"container": "adguardhome-8080", "stack": "adguard", "image": "sha256:old", "current": "", "latest": ""}
        server.LATEST["updates"] = {"items": [item, {**item, "container": "caddy", "stack": "caddy", "current": "2.11.7", "latest": "2.11.9"}], "checked": 5}
        server.LATEST["attention"] = {"items": [], "urgent": None, "sources_down": []}
        server.LATEST["inputs"] = None
        self.assertEqual(json.loads(self.call("/api/attention", cookie=self.cookie())[2])["updates"], 2)
        server.LATEST["inputs"] = {"containers": [{"Names": ["/adguardhome-8080"], "ImageID": "sha256:new"}, {"Names": ["/caddy"], "ImageID": "sha256:old"}]}
        got = json.loads(self.call("/api/updates", cookie=self.cookie())[2])
        self.assertEqual(got, {"checked": 5, "items": [{"name": "caddy", "stack": "caddy", "current": "2.11.7", "latest": "2.11.9"}]})
        server.LATEST["inputs"] = {"containers": ["nonsense"]}
        self.assertEqual(self.call("/api/attention", cookie=self.cookie())[0], 200)


class AdminRoutes(Base):
    IPTV_LIST = "#EXTM3U\n#EXTINF:-1,A\nhttp://a.example/1\n"

    def fresh_iptv(self):
        self.addCleanup(server.LATEST.__setitem__, "iptv", server.LATEST["iptv"])
        server.LATEST["iptv"] = {"lists": [], "playlist": "", "counts": None, "checked": 0, "checking": False}

    def iptv_post(self, path, obj=None):
        return self.call(path, "POST", cookie=self.cookie(), body=json.dumps(obj or {}))

    def iptv_lists(self):
        return json.loads(self.call("/api/iptv", cookie=self.cookie())[2])["lists"]

    def test_iptv_add_by_address(self):
        self.fresh_iptv()
        self.assertEqual(self.iptv_post("/api/iptv/lists", {"url": "https://example.org/a.m3u8", "name": "A"})[0], 200)
        self.assertEqual([(x["name"], x["kind"]) for x in self.iptv_lists()], [("A", "url")])

    def test_iptv_refuses_a_bad_address(self):
        self.fresh_iptv()
        self.assertEqual(self.iptv_post("/api/iptv/lists", {"url": "file:///etc/passwd"})[0], 400)

    def test_iptv_refuses_the_same_address_twice(self):
        self.fresh_iptv()
        self.iptv_post("/api/iptv/lists", {"url": "https://example.org/a.m3u8"})
        self.assertEqual(self.iptv_post("/api/iptv/lists", {"url": "https://example.org/a.m3u8"})[0], 409)

    def test_iptv_upload_a_file(self):
        self.fresh_iptv()
        self.assertEqual(self.iptv_post("/api/iptv/upload", {"name": "mine.m3u", "content": self.IPTV_LIST})[0], 200)
        lst = self.iptv_lists()[0]
        self.assertEqual((lst["name"], lst["kind"]), ("mine.m3u", "file"))
        self.assertTrue(os.path.exists(server.iptv_file(lst["id"])))

    def test_iptv_upload_must_be_a_playlist(self):
        self.fresh_iptv()
        self.assertEqual(self.iptv_post("/api/iptv/upload", {"name": "x", "content": "<html>"})[0], 400)

    def test_iptv_delete_removes_list_file_and_channels(self):
        self.fresh_iptv()
        self.iptv_post("/api/iptv/upload", {"name": "mine.m3u", "content": self.IPTV_LIST})
        lst = self.iptv_lists()[0]
        self.assertEqual(self.iptv_post(f"/api/iptv/lists/{lst['id']}/delete")[0], 200)
        self.assertEqual(self.iptv_lists(), [])
        self.assertFalse(os.path.exists(server.iptv_file(lst["id"])))

    def test_iptv_delete_unknown_is_404(self):
        self.fresh_iptv()
        self.assertEqual(self.iptv_post("/api/iptv/lists/nope/delete")[0], 404)

    def test_iptv_channels_of_a_list(self):
        self.fresh_iptv()
        server.LATEST["iptv"]["lists"] = [{"id": "x1", "name": "n", "kind": "url", "url": "http://e", "checked": 1, "error": "",
                                          "rows": [{"info": "#EXTINF:-1,A", "url": "http://a/1", "opts": [], "state": "lag"}]}]
        status, _, data = self.call("/api/iptv/channels?id=x1", cookie=self.cookie())
        self.assertEqual((status, json.loads(data)["channels"][0]["state"]), (200, "lag"))
        self.assertEqual(self.call("/api/iptv/channels?id=nope", cookie=self.cookie())[0], 404)

    def test_iptv_check_now(self):
        self.fresh_iptv()
        self.assertEqual(self.iptv_post("/api/iptv/check")[0], 200)

    def test_iptv_changes_need_the_login(self):
        for path in ("/api/iptv/lists", "/api/iptv/upload", "/api/iptv/check", "/api/iptv/lists/x/delete"):
            self.assertEqual(self.call(path, "POST", body="{}")[0], 401, path)

    def test_iptv_page_needs_the_login(self):
        self.assertEqual(self.call("/admin/iptv.html")[0], 302)
        self.assertEqual(self.call("/admin/iptv.html", cookie=self.cookie())[0], 200)

    def test_landing_goes_to_the_owner_page(self):
        status, headers, _ = self.call("/", cookie=self.cookie())
        self.assertEqual((status, headers["Location"]), (302, "/admin/"))
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_landing_ignores_next_so_ports_cannot_bounce_forever(self):
        # we only get here with ?login=1 when another port just refused this cookie: sending it back would loop
        target = urllib.parse.quote(f"http://{HOST}:8800/x", safe="")
        for query in (f"?login=1&next={target}", f"?next={target}", "?next=http%3A%2F%2Fevil.example%2F"):
            self.assertEqual(self.call(f"/{query}", cookie=self.cookie())[1]["Location"], "/admin/", query)

    def test_bare_admin_gets_its_slash(self):
        status, headers, _ = self.call("/admin", cookie=self.cookie())
        self.assertEqual((status, headers["Location"]), (302, "/admin/"))

    def test_owner_page_and_apis_open(self):
        for path in ("/admin/", "/admin/app.js", "/api/attention", "/api/arrivals", "/api/news?topic=opened"):
            self.assertEqual(self.call(path, cookie=self.cookie())[0], 200, path)

    def test_admin_news_keeps_feed_errors(self):
        self.assertIn("errors", json.loads(self.call("/api/news?topic=all", cookie=self.cookie())[2]))

    def test_expired_cookie_counts_as_logged_out(self):
        expired = self.cookie(time.time() - 1)
        self.assertEqual(self.call("/api/attention", cookie=expired)[0], 401)
        self.assertEqual(self.call("/", cookie=expired)[0], 200)


class Login(Base):
    def test_right_password_sets_the_cookie(self):
        status, headers, data = self.login()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data), {"ok": True, "next": "/admin/"})
        cookie = headers["Set-Cookie"]
        for part in ("nas_admin=", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=2592000"):
            self.assertIn(part, cookie)
        self.assertEqual(self.call("/api/attention", cookie=cookie.split(";")[0])[0], 200)

    def test_without_remember_there_is_no_max_age(self):
        self.assertNotIn("Max-Age", self.login(remember=False)[1]["Set-Cookie"])

    def test_wrong_password(self):
        status, headers, data = self.login("nope")
        self.assertEqual((status, json.loads(data)["error"]), (401, "wrong"))
        self.assertNotIn("Set-Cookie", headers)

    def test_sixth_attempt_must_wait_even_with_the_right_password(self):
        for _ in range(5):
            self.assertEqual(self.login("nope")[0], 401)
        status, headers, data = self.login()
        self.assertEqual(status, 429)
        d = json.loads(data)
        self.assertEqual(d["error"], "wait")
        self.assertGreater(d["retry_after"], 0)
        self.assertNotIn("Set-Cookie", headers)

    def test_success_clears_the_count(self):
        for _ in range(4):
            self.login("nope")
        self.assertEqual(self.login()[0], 200)
        for _ in range(4):
            self.assertEqual(self.login("nope")[0], 401)

    def test_evil_next_falls_back(self):
        self.assertEqual(json.loads(self.login(next_url="http://evil.example/")[2])["next"], "/admin/")

    def test_good_next_is_returned(self):
        url = f"http://{HOST}:8800/"
        self.assertEqual(json.loads(self.login(next_url=url)[2])["next"], url)

    def test_bad_bodies_are_refused(self):
        for body in ("", "not json", "[]", '{"pw": 5}', '{"remember": true}'):
            self.assertEqual(self.call("/api/login", "POST", body=body)[0], 400, body)

    def test_huge_body_is_refused(self):
        self.assertEqual(self.call("/api/login", "POST", body="x" * 5000)[0], 413)

    def test_logout_clears_the_cookie(self):
        status, headers, _ = self.call("/api/logout", "POST", cookie=self.cookie())
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])


class SettingsPage(Base):
    def test_settings_page_needs_login(self):
        for path in ("/admin/settings", "/admin/settings/", "/admin/settings.html", "/admin/settings.js", "/admin/settings.css",
                     "/%61dmin/settings", "/x/../admin/settings.html"):
            status, headers, data = self.call(path)
            self.assertEqual(status, 302, path)
            self.assertIn("/?login=1&next=", headers["Location"], path)
            self.assertEqual(data, b"", path)

    def test_settings_page_served_when_logged_in(self):
        for path in ("/admin/settings", "/admin/settings/"):
            status, _, data = self.call(path, cookie=self.cookie())
            self.assertEqual(status, 200, path)
            self.assertIn(b"settings.js", data)
        self.assertEqual(self.call("/admin/settings.js", cookie=self.cookie())[0], 200)

    def test_admin_page_links_to_settings(self):
        self.assertIn(b'href="/admin/settings"', self.call("/admin/", cookie=self.cookie())[2])


class Account(Base):
    def setUp(self):
        super().setUp()
        write_auth(PW_HASH, KEY)
        self.addCleanup(write_auth, PW_HASH, KEY)
        real = auth.save
        self.addCleanup(setattr, auth, "save", real)

    def change(self, cookie, current=PW, new="a new password"):
        return self.call("/api/account/password", "POST", cookie=cookie, body=json.dumps({"current": current, "new": new}))

    def ok(self, cookie):
        return self.call("/api/attention", cookie=cookie)[0] == 200

    def test_account_routes_need_login(self):
        self.assertEqual(self.change(None)[0], 401)
        self.assertEqual(self.call("/api/account/logout-everywhere", "POST", body="{}")[0], 401)
        self.assertTrue(auth.login_ok(PW))

    def test_change_keeps_this_session_and_ends_others(self):
        a, b = self.cookie(), self.cookie()
        status, headers, _ = self.change(a)
        self.assertEqual(status, 200)
        new_cookie = headers["Set-Cookie"].split(";")[0]
        self.assertTrue(self.ok(new_cookie))
        self.assertFalse(self.ok(b))
        self.assertTrue(auth.login_ok("a new password"))
        self.assertFalse(auth.login_ok(PW))

    def test_change_keeps_remember_setting(self):
        short = self.cookie()   # expires in 60 s, so not "remember"
        self.assertNotIn("Max-Age", self.change(short)[1]["Set-Cookie"])
        write_auth(PW_HASH, KEY)
        long = self.cookie(time.time() + 20 * 86400)
        self.assertIn("Max-Age=2592000", self.change(long)[1]["Set-Cookie"])

    def test_wrong_current_is_throttled_like_login(self):
        cookie = self.cookie()
        for _ in range(5):
            status, _, data = self.change(cookie, current="wrong")
            self.assertEqual(status, 403)
        status, _, data = self.change(cookie, current="wrong")
        self.assertEqual(status, 429)
        self.assertIn("retry_after", json.loads(data))
        self.assertEqual(self.change(cookie)[0], 429)   # even with the right one, until the wait is over
        self.assertTrue(auth.login_ok(PW))

    def test_short_new_password_400(self):
        self.assertEqual(self.change(self.cookie(), new="short")[0], 400)
        self.assertTrue(auth.login_ok(PW))

    def test_wrong_types_400(self):
        status, _, _ = self.call("/api/account/password", "POST", cookie=self.cookie(), body=json.dumps({"current": 1, "new": 2}))
        self.assertEqual(status, 400)

    def test_logout_everywhere_ends_this_session_too(self):
        cookie = self.cookie()
        status, headers, _ = self.call("/api/account/logout-everywhere", "POST", cookie=cookie, body="{}")
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertFalse(self.ok(cookie))
        self.assertTrue(auth.login_ok(PW))

    def test_read_only_or_missing_auth_file_says_so(self):
        auth.save = lambda *a: (_ for _ in ()).throw(OSError("read-only"))
        self.assertEqual(self.change(self.cookie())[0], 503)
        self.assertEqual(self.call("/api/account/logout-everywhere", "POST", cookie=self.cookie(), body="{}")[0], 503)
        self.assertTrue(auth.login_ok(PW))


TOKEN = "t" * 32
BEARER = {"Authorization": "Bearer " + TOKEN}


class Desk(Base):
    """The desk display's two endpoints: bearer token only, off when DESK_TOKEN is unset."""

    def setUp(self):
        super().setUp()
        os.environ["DESK_TOKEN"] = TOKEN
        self.notes = []
        real_note, real_now, real_save = server.send_note, server.local_now, server.save_state
        server.send_note = lambda title, detail: self.notes.append(title)
        server.local_now = lambda: server.datetime(2026, 12, 18, 14, 0)
        server.save_state = lambda: None
        server.STATE.pop("desk", None)
        self.addCleanup(setattr, server, "send_note", real_note)
        self.addCleanup(setattr, server, "local_now", real_now)
        self.addCleanup(setattr, server, "save_state", real_save)
        self.addCleanup(os.environ.pop, "DESK_TOKEN", None)

    def battery(self, body, headers=BEARER):
        return self.call("/api/desk/battery", "POST", body=json.dumps(body), headers=headers)[0]

    def test_off_without_token_env(self):
        os.environ["DESK_TOKEN"] = ""
        self.assertEqual(self.call("/api/desk", headers=BEARER)[0], 404)
        self.assertEqual(self.battery({"level": 50, "charging": False}), 404)

    def test_wrong_or_missing_token(self):
        self.assertEqual(self.call("/api/desk")[0], 401)
        self.assertEqual(self.call("/api/desk", headers={"Authorization": "Bearer x"})[0], 401)
        self.assertEqual(self.call("/api/desk", cookie=self.cookie())[0], 401)   # the admin cookie gives no access here
        self.assertEqual(self.battery({"level": 50, "charging": False}, headers={}), 401)

    def test_get_shape(self):
        status, _, data = self.call("/api/desk", headers=BEARER)
        self.assertEqual(status, 200)
        body = json.loads(data)
        self.assertEqual(set(body), {"status", "weather", "trip", "now"})
        self.assertIsInstance(body["status"]["ok"], bool)

    def test_the_trip_comes_from_the_bots_file(self):
        """With the bot off, or never installed, the display works as before."""
        real = server.TRIP
        self.addCleanup(setattr, server, "TRIP", real)
        server.TRIP = os.path.join(tempfile.mkdtemp(), "next.json")
        ask = lambda: json.loads(self.call("/api/desk", headers=BEARER)[2])["trip"]
        self.assertIsNone(ask())
        leave = int(time.time()) + 1800
        trip = {"leave": leave, "arrive": leave + 2400, "title": "Analisi 1", "way": "M3 → S5", "live": "", "checked": 0,
                "trouble": "", "strike": "treni"}
        with open(server.TRIP, "w", encoding="utf-8") as f:
            json.dump(trip, f)
        self.assertEqual(ask(), trip)
        with open(server.TRIP, "wb") as f:
            f.write(b"\xff\xfe")
        self.assertIsNone(ask())

    def test_post_battery(self):
        self.assertEqual(self.battery({"level": 25, "charging": False}), 204)
        self.assertEqual(self.notes, ["Carica lo schermo (25 %)"])
        self.assertEqual(self.battery({"level": "x", "charging": False}), 400)
        self.assertEqual(self.battery({"level": 101, "charging": False}), 400)
        self.assertEqual(self.battery({"level": 50, "charging": "yes"}), 400)
        self.assertEqual(self.notes, ["Carica lo schermo (25 %)"])

    def test_night_reminder_goes_out_at_six_from_the_loop(self):
        server.local_now = lambda: server.datetime(2026, 12, 18, 23, 30)
        self.assertEqual(self.battery({"level": 80, "charging": True}), 204)
        self.assertEqual(self.notes, [])
        server.local_now = lambda: server.datetime(2026, 12, 19, 6, 0)
        empty = {"netwatch": None, "kuma": None, "prom": None, "restarts": None, "stuck": None, "containers": None}
        real_scan = server.scan_containers
        server.scan_containers = lambda c: None
        self.addCleanup(setattr, server, "scan_containers", real_scan)
        server.attention_tick(gather=lambda now: (dict(empty), []))
        self.assertEqual(self.notes, ["Stacca il caricatore (80 %)"])

    def stub_details(self, lan=lambda: [{"name": "laptop", "ip": "192.0.2.11"}]):
        """Stub the details readers; returns a call counter."""
        calls = []
        def wrap(fn):
            def inner():
                calls.append(fn)
                return fn()
            return inner
        names = ("read_live", "read_tailscale", "read_lan")
        reals = [getattr(server, n) for n in names]
        server.read_live = wrap(lambda: {"ping": 9.0, "rx": 1e6, "tx": 2e5})
        server.read_tailscale = wrap(lambda: [{"name": "nas", "online": True, "seen": None}])
        server.read_lan = wrap(lan)
        server.LATEST.pop("details", None)
        for n, r in zip(names, reals):
            self.addCleanup(setattr, server, n, r)
        self.addCleanup(server.LATEST.pop, "details", None)
        return calls

    def test_router_names_over_udp(self):
        import socket as so
        fake = so.socket(so.AF_INET, so.SOCK_DGRAM)
        fake.bind(("127.0.0.1", 0))
        def answer():
            for _ in range(2):
                q, addr = fake.recvfrom(512)
                name = b"\x06laptop\x03lan\x00" if b"\x0211\x01" in q else None   # knows 192.0.2.11 only
                if name:
                    rr = b"\xc0\x0c" + bytes.fromhex("000c000100000e10") + len(name).to_bytes(2, "big") + name
                    fake.sendto(q[:2] + bytes.fromhex("818000010001" "00000000") + q[12:] + rr, addr)
                else:
                    fake.sendto(q[:2] + bytes.fromhex("818300010000" "00000000") + q[12:], addr)
        threading.Thread(target=answer, daemon=True).start()
        self.addCleanup(fake.close)
        server.LATEST.pop("ptr", None)
        self.addCleanup(server.LATEST.pop, "ptr", None)
        names = server.read_router_names(["192.0.2.10", "192.0.2.11"], dns=fake.getsockname())
        self.assertEqual(names, {"192.0.2.11": "laptop.lan"})

    def test_details_gate(self):
        self.stub_details()
        self.assertEqual(self.call("/api/desk/details")[0], 401)
        self.assertEqual(self.call("/api/desk/details", headers={"Authorization": "Bearer x"})[0], 401)
        self.assertEqual(self.call("/api/desk/details", cookie=self.cookie())[0], 401)
        os.environ["DESK_TOKEN"] = ""
        self.assertEqual(self.call("/api/desk/details", headers=BEARER)[0], 404)

    def test_details_shape(self):
        self.stub_details()
        status, _, data = self.call("/api/desk/details", headers=BEARER)
        self.assertEqual(status, 200)
        body = json.loads(data)
        self.assertEqual(set(body), {"now", "weather", "storage", "network", "tailscale", "lan"})
        self.assertEqual(body["lan"], [{"name": "laptop", "ip": "192.0.2.11"}])
        self.assertEqual(body["network"]["ping"], 9.0)

    def test_details_dead_source_is_null(self):
        def boom():
            raise OSError("adguard down")
        self.stub_details(lan=boom)
        body = json.loads(self.call("/api/desk/details", headers=BEARER)[2])
        self.assertIsNone(body["lan"])
        self.assertEqual(body["tailscale"][0]["name"], "nas")

    def test_details_cached(self):
        calls = self.stub_details()
        self.call("/api/desk/details", headers=BEARER)
        self.call("/api/desk/details", headers=BEARER)
        self.assertEqual(len(calls), 3)   # one round of the three readers

    def test_push_switch_off_silences_reminders(self):
        real = server.alert_rules
        server.alert_rules = lambda: {**real(), "push": False}
        self.addCleanup(setattr, server, "alert_rules", real)
        self.assertEqual(self.battery({"level": 25, "charging": False}), 204)
        self.assertEqual(self.notes, [])


class NotConfigured(unittest.TestCase):
    """Missing settings: login refused, locked routes stay locked, guests unaffected."""

    @classmethod
    def setUpClass(cls):
        remove_auth()
        cls.httpd = server.make_server(0)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path, method="GET", body=None, cookie=None):
        c = http.client.HTTPConnection(HOST, self.port, timeout=10)
        c.request(method, path, body=body, headers={"Cookie": cookie} if cookie else {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_login_says_not_configured(self):
        status, data = self.call("/api/login", "POST", json.dumps({"pw": "x"}))
        self.assertEqual((status, json.loads(data)["error"]), (503, "not_configured"))

    def test_guest_page_still_works(self):
        self.assertEqual(self.call("/")[0], 200)
        self.assertEqual(self.call("/api/public/summary")[0], 200)

    def test_everything_else_stays_locked_even_with_a_token_signed_by_an_empty_key(self):
        forged = f"nas_admin={auth.make_token('', time.time() + 60)}"
        self.assertEqual(self.call("/api/attention", cookie=forged)[0], 401)
        self.assertEqual(self.call("/admin/", cookie=forged)[0], 302)


if __name__ == "__main__":
    unittest.main()
