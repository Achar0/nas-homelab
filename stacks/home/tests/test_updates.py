import json
import os
import sys
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import updates  # noqa: E402

OURS = ["adguard/adguardhome@sha256:aaa"]


def registry(digest, release="v3.0.0", login=False):
    """A fake registry + GitHub. Returns (fetch, the addresses asked)."""
    asked = []

    def fetch(url, headers=None, method="GET"):
        asked.append(url)
        if url.startswith("https://api.github.com/"):
            return {}, json.dumps({"tag_name": release}).encode()
        if "/token?" in url:
            return {}, b'{"token": "pass"}'
        if login and "Authorization" not in (headers or {}):
            raise urllib.error.HTTPError(url, 401, "login", {
                "WWW-Authenticate": 'Bearer realm="https://auth.example/token",service="s",scope="repository:x:pull"'}, None)
        return {"Docker-Content-Digest": digest}, b""
    return fetch, asked


class Names(unittest.TestCase):
    def test_parse_image(self):
        for ref, want in (("caddy:2.11.7", ("registry-1.docker.io", "library/caddy", "2.11.7")),
                          ("adguard/adguardhome", ("registry-1.docker.io", "adguard/adguardhome", "latest")),
                          ("ghcr.io/a/b:3@sha256:1", ("ghcr.io", "a/b", "3")),
                          ("localhost:5000/a:b", ("localhost:5000", "a", "b")), ("sha256:abc", None)):
            self.assertEqual(updates.parse_image(ref), want)

    def test_newer_compares_numbers_not_text(self):
        self.assertTrue(updates.newer("v3.5.0", "v3.17.0"))
        self.assertFalse(updates.newer("3.6.3", "v3.6.3"))
        self.assertFalse(updates.newer("3.6.3", "3.7.0-rc1"))   # not a finished version
        self.assertFalse(updates.newer("latest", "3.7.0"))


class Check(unittest.TestCase):
    def test_moving_tag(self):
        self.assertIsNone(updates.check_one("adguard/adguardhome:latest", OURS, registry("sha256:aaa")[0]))
        self.assertEqual(updates.check_one("adguard/adguardhome:latest", OURS, registry("sha256:bbb")[0]), "")

    def test_registry_that_wants_an_anonymous_pass(self):
        fetch, asked = registry("sha256:aaa", login=True)
        self.assertIsNone(updates.check_one("ghcr.io/a/b:latest", OURS, fetch))
        self.assertIn("https://auth.example/token?service=s&scope=repository%3Ax%3Apull", asked)

    def test_fixed_version_asks_github(self):
        fetch, asked = registry("sha256:zzz", release="v2.12.0")
        self.assertEqual(updates.check_one("caddy:2.11.7", OURS, fetch), "2.12.0")
        self.assertEqual(asked, ["https://api.github.com/repos/caddyserver/caddy/releases/latest"])

    def test_built_here_is_left_out(self):
        fetch, asked = registry("sha256:bbb")
        self.assertIsNone(updates.check_one("home:local", [], fetch))
        self.assertEqual(asked, [])

    def test_one_row_per_image_and_a_dead_registry_hides_nothing(self):
        def row(name, ref, digests=OURS):
            return {"container": name, "stack": name, "ref": ref, "image": "sha256:1", "digests": digests}
        good, _ = registry("sha256:bbb")

        def fetch(url, *a):
            if "dead" in url:
                raise OSError("down")
            return good(url, *a)
        logged = []
        got = updates.check([row("dead", "dead.example/x:latest"), row("web", "ghcr.io/p/p:latest"), row("exporter", "ghcr.io/p/p:latest"),
                             row("qbt", "ugreen/qbittorrent:v1")], fetch, lambda *a: logged.append(a))
        self.assertEqual([(u["container"], u["latest"]) for u in got], [("web", "")])
        self.assertEqual(len(logged), 1)

    def test_only_https(self):
        with self.assertRaises(ValueError):
            updates._open("http://example.com/")


class ImageName(unittest.TestCase):
    def test_readable(self):
        for ref, name in (("prom/node-exporter:v1.9.1", "Node Exporter"), ("caddy:2.11.7", "Caddy"), ("tailscale/tailscale:latest", "Tailscale"),
                          ("ghcr.io/tecnativa/docker-socket-proxy:latest", "Docker Socket Proxy"), ("sha256:1234", "")):
            self.assertEqual(updates.image_name(ref), name)


if __name__ == "__main__":
    unittest.main()
