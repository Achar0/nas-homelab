import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import episodes  # noqa: E402

NOW = 1_800_000_000
HOUR = 3600
FEED = "https://feeds.example/show?id=1"


def title(n, extra="1080p"):
    return f"[Group] Sample Show - {n:02d} [{extra}]"


def feed(*entries):
    rows = "".join(f'<item><title>{t}</title><enclosure url="{u}" type="application/x-bittorrent"/></item>' for t, u in entries)
    return f"<rss><channel><title>x</title>{rows}</channel></rss>".encode()


def subs(links=(), have=(), **more):
    return {"feeds": [{"url": FEED, "show": "Sample Show", "filter": "720", "failing": False, "checked": NOW, "have": set(have), **more}],
            "links": set(links)}


class Check(unittest.TestCase):
    def setUp(self):
        self.state = {}

    def look(self, entries, now=NOW, **kw):
        def fetch(url):
            if entries is None:
                raise OSError("no answer")
            return feed(*entries)
        return episodes.check(subs(**kw), fetch, self.state, now)

    def names(self, *a, **kw):
        return [m["name"] for m in self.look(*a, **kw)["missing"]]

    def test_an_episode_is_missing_after_six_hours(self):
        old, new = (title(1), "u1"), (title(2), "u2")
        self.look([old], links=["u1"])
        self.assertEqual(self.names([old, new], NOW + HOUR, links=["u1"]), [])
        self.assertEqual(self.names([old, new], NOW + 6 * HOUR, links=["u1"]), [])
        late = self.look([old, new], NOW + 8 * HOUR, links=["u1"])["missing"]
        self.assertEqual(late, [{"name": "Sample Show E02", "since": NOW + HOUR}])
        self.assertEqual(self.names([old, new], NOW + 9 * HOUR, links=["u1", "u2"]), [])   # it came after all

    def test_what_was_there_at_the_first_look_is_not_reported(self):
        self.look([(title(1), "u1")])
        self.assertEqual(self.names([(title(1), "u1")], NOW + 9 * HOUR), [])

    def test_filtered_versions_and_other_versions_of_the_same_episode(self):
        self.look([])
        both = [(title(2), "u2"), (title(2, "720p"), "small"), (title(2) + " v2", "again")]
        self.look(both, NOW, have=["E02"])
        self.assertEqual(self.names(both, NOW + 9 * HOUR, have=["E02"]), [])
        self.state.clear()
        self.look([])
        self.look(both, NOW)
        self.assertEqual(self.names(both, NOW + 9 * HOUR), ["Sample Show E02"])   # one line, not two

    def test_a_silent_feed_keeps_what_was_waiting(self):
        self.look([])
        self.look([(title(2), "u2")])
        self.assertEqual(self.names(None, NOW + 9 * HOUR), ["Sample Show E02"])
        self.assertEqual(self.names(None, NOW + 9 * HOUR, links=["u2"]), [])

    def test_between_two_reads_of_the_feeds(self):
        self.look([])
        self.look([(title(2), "u2")])
        again = lambda **kw: episodes.check(subs(**kw), None, self.state, NOW + 9 * HOUR)["missing"]
        self.assertEqual([m["name"] for m in again()], ["Sample Show E02"])
        self.assertEqual(again(links=["u2"]), [])

    def test_forgotten_when_it_leaves_the_feed_or_after_a_week(self):
        self.look([])
        self.look([(title(2), "u2")])
        self.assertEqual(self.names([(title(2), "u2")], NOW + 8 * 24 * HOUR), [])
        self.assertEqual(self.names([(title(2), "u2")], NOW + 9 * HOUR), ["Sample Show E02"])
        self.assertEqual(self.names([], NOW + 9 * HOUR), [])

    def test_unsubscribed_feeds_are_forgotten(self):
        self.look([])
        self.look([(title(2), "u2")])
        episodes.check({"feeds": [], "links": set()}, None, self.state, NOW)
        self.assertEqual(self.state, {"known": {}, "waiting": {}, "failing": {}})

    def test_a_feed_in_error_counts_after_six_hours(self):
        self.assertEqual(self.look([], failing=True)["failing"], [])
        self.assertEqual(self.look([], NOW + 7 * HOUR, failing=True)["failing"], ["feeds.example"])
        self.assertEqual(self.look([], NOW + 8 * HOUR)["failing"], [])
        self.assertEqual(self.look([], NOW + 9 * HOUR, failing=True)["failing"], [])

    def test_when_it_last_looked(self):
        self.assertEqual(self.look([], checked=NOW - 5)["looked"], NOW - 5)
        self.assertIsNone(self.look([], checked=None)["looked"])


class Filter(unittest.TestCase):
    def test_reads_it_as_autobangumi_does(self):
        self.assertTrue(episodes.unwanted("Show 01-12 [1080p]", r"720,\d+-\d+"))
        self.assertTrue(episodes.unwanted("show [jptc]", "720,JPTC"))
        self.assertFalse(episodes.unwanted("Show - 03 [1080p]", r"720,\d+-\d+"))
        self.assertFalse(episodes.unwanted("Show", ""))
        self.assertTrue(episodes.unwanted("Show (v2", "(v2"))   # not a valid pattern: taken literally


class Feed(unittest.TestCase):
    def test_not_a_feed(self):
        with self.assertRaises(ValueError):
            episodes.items(b"<html>")

    def test_items_without_a_download_are_skipped(self):
        self.assertEqual(episodes.items(b"<rss><channel><item><title>x</title></item></channel></rss>"), [])


class Read(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "data.db")

    def test_reads_the_subscriptions(self):
        db = sqlite3.connect(self.path)
        db.executescript(f"""
            CREATE TABLE bangumi (id INTEGER, official_title TEXT, filter TEXT, rss_link TEXT, deleted BOOLEAN, archived BOOLEAN);
            CREATE TABLE rssitem (id INTEGER, url TEXT, aggregate BOOLEAN, enabled BOOLEAN, connection_status TEXT, last_checked_at TEXT);
            CREATE TABLE torrent (id INTEGER, bangumi_id INTEGER, name TEXT, url TEXT, downloaded BOOLEAN);
            INSERT INTO bangumi VALUES (1, 'Sample Show', '720', '{FEED},https://other.example/', 0, 0), (2, 'Gone', '', 'https://gone.example/', 1, 0);
            INSERT INTO rssitem VALUES (1, '{FEED}', 0, 1, 'healthy', '2027-01-15T08:00:00+00:00'), (2, 'https://gone.example/', 0, 1, 'error', NULL),
                                       (3, 'https://off.example/', 0, 0, 'error', NULL);
            INSERT INTO torrent VALUES (1, 1, '[Group] Sample Show - 01 [1080p]', 'u1', 1), (2, 1, '[Group] Sample Show - 02 [1080p]', 'u2', 0);
        """)
        db.close()
        got = episodes.read(self.path)
        self.assertEqual(got, {"links": {"u1"}, "feeds": [{"url": FEED, "show": "Sample Show", "filter": "720", "failing": False,
                                                          "checked": 1_800_000_000.0, "have": {"E01"}}]})

    def test_no_database_is_an_error_and_makes_no_file(self):
        with self.assertRaises(sqlite3.Error):
            episodes.read(self.path)
        self.assertFalse(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
