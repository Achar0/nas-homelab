import json
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desk  # noqa: E402

DAY = datetime(2026, 12, 18, 14, 0)


def at(h, m=0, day=18):
    return datetime(2026, 12, day, h, m)


class Token(unittest.TestCase):
    def test_token(self):
        self.assertTrue(desk.token_ok("Bearer abc", "abc"))
        self.assertFalse(desk.token_ok("Bearer abd", "abc"))
        self.assertFalse(desk.token_ok(None, "abc"))
        self.assertFalse(desk.token_ok("abc", "abc"))
        self.assertFalse(desk.token_ok("Bearer ", ""))


class Status(unittest.TestCase):
    def test_status_ok_and_order(self):
        self.assertEqual(desk.status([]), {"ok": True, "items": []})
        items = [{"id": "a", "title": "A", "level": "normal", "detail": "x"},
                 {"id": "b", "title": "B", "level": "urgent", "detail": "y"}]
        self.assertEqual(desk.status(items), {"ok": False, "items": [{"title": "B", "level": "urgent"},
                                                                      {"title": "A", "level": "normal"}]})

    def test_resolved_items_are_not_problems(self):
        items = [{"title": "Homepage is down", "level": "normal", "resolved": True},
                 {"title": "Flagged", "level": "normal", "resolved": False}]
        self.assertEqual(desk.status(items), {"ok": False, "items": [{"title": "Flagged", "level": "normal"}]})
        self.assertEqual(desk.status(items[:1]), {"ok": True, "items": []})

    def test_view_shape(self):
        v = desk.view({"items": []}, None, None, 1797528912.7)
        self.assertEqual(v, {"status": {"ok": True, "items": []}, "weather": None, "trip": None, "now": 1797528912})


class Trip(unittest.TestCase):
    """The file of quando-esco: its format is in that repo's README."""
    GOOD = {"leave": 1771836060, "arrive": 1771838520, "title": "Analisi 1", "way": "M3 09:47 → S5 09:58",
            "live": "M3 09:47 → S5 09:58 (+6)", "checked": 1771835400, "trouble": "", "strike": "Trenord"}

    def test_passed_on_as_it_is(self):
        self.assertEqual(desk.trip(json.dumps(self.GOOD), 1771835500), self.GOOD)
        self.assertEqual(desk.trip(json.dumps(self.GOOD | {"extra": 1}), 1771835500), self.GOOD)

    def test_a_bot_that_knows_nothing_of_strikes(self):
        for old in ({k: v for k, v in self.GOOD.items() if k != "strike"}, self.GOOD | {"strike": None}):
            self.assertEqual(desk.trip(json.dumps(old), 1771835500), self.GOOD | {"strike": ""})

    def test_nothing_to_leave_for(self):
        self.assertIsNone(desk.trip("{}", 1771835500))
        self.assertIsNone(desk.trip(json.dumps(self.GOOD), 1771836060 + 601))      # the bot stopped before taking it away

    def test_a_broken_file_shows_nothing(self):
        for text in ("", "[]", "null", "3", '{"leave": ', json.dumps(self.GOOD | {"leave": "soon"}), json.dumps(self.GOOD | {"arrive": None}),
                     '{"leave": 1e999}', json.dumps({k: v for k, v in self.GOOD.items() if k != "way"})):
            self.assertIsNone(desk.trip(text, 1771835500), text)

    def test_long_texts_are_cut(self):
        self.assertEqual(len(desk.trip(json.dumps(self.GOOD | {"title": "x" * 999}), 1771835500)["title"]), 200)


class Battery(unittest.TestCase):
    def test_low_fires_once(self):
        s = {}
        self.assertEqual(desk.battery(s, 30, False, DAY), [])
        self.assertEqual(desk.battery(s, 25, False, DAY), ["Carica lo schermo (25 %)"])
        self.assertEqual(desk.battery(s, 24, False, DAY), [])
        self.assertEqual(desk.battery(s, 26, False, DAY), [])
        self.assertEqual(desk.battery(s, 25, False, DAY), [])   # hovering at the threshold: still one push

    def test_low_rearms_on_charging(self):
        s = {}
        desk.battery(s, 25, False, DAY)
        self.assertEqual(desk.battery(s, 30, True, DAY), [])
        self.assertEqual(desk.battery(s, 25, False, DAY), ["Carica lo schermo (25 %)"])

    def test_full_fires_once_and_rearms_on_unplug(self):
        s = {}
        self.assertEqual(desk.battery(s, 80, True, DAY), ["Stacca il caricatore (80 %)"])
        self.assertEqual(desk.battery(s, 79, True, DAY), [])
        self.assertEqual(desk.battery(s, 80, True, DAY), [])
        self.assertEqual(desk.battery(s, 80, False, DAY), [])
        self.assertEqual(desk.battery(s, 80, True, DAY), ["Stacca il caricatore (80 %)"])

    def test_quiet_hours_hold_then_release(self):
        s = {}
        self.assertEqual(desk.battery(s, 80, True, at(23, 30)), [])
        self.assertEqual(desk.due(s, at(5, 59, 19)), [])
        self.assertEqual(desk.due(s, at(6, 0, 19)), ["Stacca il caricatore (80 %)"])
        self.assertEqual(desk.due(s, at(6, 1, 19)), [])

    def test_held_dropped_if_condition_gone(self):
        s = {}
        desk.battery(s, 80, True, at(2))
        desk.battery(s, 85, False, at(3))
        self.assertEqual(desk.due(s, at(6)), [])

    def test_held_once_even_if_reported_again(self):
        s = {}
        desk.battery(s, 80, True, at(23, 30))
        desk.battery(s, 79, True, at(23, 45))
        desk.battery(s, 82, True, at(23, 50))
        # one held reminder, sent with the latest level
        self.assertEqual(desk.due(s, at(6, 0, 19)), ["Stacca il caricatore (82 %)"])


if __name__ == "__main__":
    unittest.main()


ARP = """IP address       HW type     Flags       HW address            Mask     Device
192.0.2.10       0x1         0x2         aa:bb:cc:dd:ee:01     *        eth0
192.0.2.11       0x1         0x2         AA:BB:CC:DD:EE:02     *        eth0
192.0.2.12       0x1         0x2         aa:bb:cc:dd:ee:03     *        eth0
192.0.2.13       0x1         0x0         00:00:00:00:00:00     *        eth0
172.17.0.2       0x1         0x2         02:42:ac:11:00:02     *        docker0
"""
CLIENTS = {
    "clients": [{"name": "Laptop", "ids": ["aa:bb:cc:dd:ee:02"]}, {"name": "phone", "ids": ["192.0.2.10"]}],
    "auto_clients": [{"ip": "192.0.2.12", "name": "tv.lan", "source": "rDNS"}, {"ip": "192.0.2.10", "name": "ignored"}],
}


class Details(unittest.TestCase):
    """GET /api/desk/details: the detail screens' data (pure parts)."""

    def test_lan_names_persistent_then_auto_then_ip(self):
        self.assertEqual(desk.lan(ARP, CLIENTS), [
            {"name": "Laptop", "ip": "192.0.2.11"},   # persistent, by MAC (case-insensitive)
            {"name": "phone", "ip": "192.0.2.10"},    # persistent, by IP, wins over the auto name
            {"name": "tv.lan", "ip": "192.0.2.12"},   # auto client
        ])

    def test_lan_skips_incomplete_and_other_interfaces(self):
        ips = [d["ip"] for d in desk.lan(ARP, None)]
        self.assertNotIn("192.0.2.13", ips)
        self.assertNotIn("172.17.0.2", ips)
        self.assertEqual(desk.lan("IP address HW type Flags HW address Mask Device\n", None), [])

    def test_lan_router_name_after_persistent_before_auto(self):
        ptr = {"192.0.2.10": "router-name", "192.0.2.12": "Living-TV.home.lan"}
        names = {d["ip"]: d["name"] for d in desk.lan(ARP, CLIENTS, ptr)}
        self.assertEqual(names["192.0.2.10"], "phone")        # the owner's AdGuard name wins
        self.assertEqual(names["192.0.2.12"], "Living-TV")    # router name, domain dropped, before AdGuard's auto name

    def test_ptr_query_packet(self):
        q = desk.ptr_query("192.0.2.10", 0x1234)
        self.assertEqual(q[:12], bytes.fromhex("123401000001000000000000"))
        self.assertEqual(q[12:], b"\x0210\x012\x010\x03192\x07in-addr\x04arpa\x00" + bytes.fromhex("000c0001"))

    def test_ptr_answer_with_compression(self):
        q = desk.ptr_query("192.0.2.10", 7)
        rdata = b"\x02tv\x04home\x00"
        answer = b"\xc0\x0c" + bytes.fromhex("000c0001") + bytes.fromhex("00000e10") + len(rdata).to_bytes(2, "big") + rdata
        reply = bytes.fromhex("000781800001000100000000") + q[12:] + answer
        self.assertEqual(desk.ptr_answer(reply), (7, "tv.home"))
        self.assertEqual(desk.ptr_answer(bytes.fromhex("000781830001000000000000") + q[12:]), (7, None))   # NXDOMAIN
        self.assertEqual(desk.ptr_answer(b"junk"), (None, None))

    def test_lan_without_adguard_uses_ips(self):
        self.assertEqual([d["name"] for d in desk.lan(ARP, None)], ["192.0.2.10", "192.0.2.11", "192.0.2.12"])

    def test_lan_named_first_then_ips_in_numeric_order(self):
        arp = "IP address HW type Flags HW address Mask Device\n" + "".join(
            f"192.0.2.{n}  0x1  0x2  aa:bb:cc:dd:ee:{n:02x}  *  eth0\n" for n in (7, 10, 30, 8))
        out = desk.lan(arp, None, {"192.0.2.30": "zeta", "192.0.2.10": "Alpha"})
        self.assertEqual([d["name"] for d in out], ["Alpha", "zeta", "192.0.2.7", "192.0.2.8"])

    def test_tailscale_online_first_then_recent(self):
        out = desk.tailscale({"nas": 1, "laptop": 0, "tablet": 0, "phone": 1}, {"laptop": 100.0, "tablet": 500.0})
        self.assertEqual([(d["name"], d["online"], d["seen"]) for d in out],
                         [("nas", True, None), ("phone", True, None), ("tablet", False, 500), ("laptop", False, 100)])

    def test_storage_shape_and_none(self):
        prom = {"free_bytes": 2e12, "free_ratio": 0.25, "md_active": 2.0, "md_required": 2.0,
                "smart_status": {"sdb": 1.0, "sda": 1.0}, "drive_temp": {"sdb": 39.4, "sda": 38.0}}
        self.assertEqual(desk.storage(prom), {"free": 2000000000000, "size": 8000000000000, "raid": [2, 2],
                                              "smart_ok": True, "temps": [38, 39]})
        self.assertFalse(desk.storage({**prom, "smart_status": {"sda": 1.0, "sdb": 0.0}})["smart_ok"])
        self.assertIsNone(desk.storage(None))
        self.assertIsNone(desk.storage({**prom, "free_bytes": None}))

    def test_network_partial(self):
        prom = {"speed_last": 930e6, "speed_median": 940e6}
        self.assertEqual(desk.network(prom, None, 0),
                         {"down": 930e6, "median": 940e6, "ping": None, "rx": None, "tx": None, "netwatch": 0})
        self.assertEqual(desk.network(None, {"ping": 9.0, "rx": 1e6, "tx": 2e5}, None)["rx"], 1e6)
        self.assertIsNone(desk.network(None, None, None))

    def test_details_keys(self):
        d = desk.details(None, None, None, [], [], 1797600000.5)
        self.assertEqual(set(d), {"now", "weather", "storage", "network", "tailscale", "lan"})
        self.assertEqual(d["now"], 1797600000)
