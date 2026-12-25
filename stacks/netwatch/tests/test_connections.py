"""Which connections are red, and when the history goes to the disk."""
import ipaddress
import json
import os
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
sys.modules.setdefault("maxminddb", types.ModuleType("maxminddb"))   # only used by the worker
import app  # noqa: E402

NAS = ipaddress.ip_address("192.168.1.14")
HIJACKED, ATTACKER, ANYONE = "1.10.16.9", "138.0.0.1", "93.184.216.34"


def listed(*nets):
    spans = sorted((int(n.network_address), int(n.broadcast_address), n.version) for n in map(ipaddress.ip_network, nets))
    return [s[0] for s in spans], spans


class Connections(unittest.TestCase):
    def setUp(self):
        ranges, history = dict(app.ranges), app.state["history"]
        self.addCleanup(lambda: (app.ranges.clear(), app.ranges.update(ranges), app.state.update(history=history, current=[])))
        for name in ("parse_proc", "send_alerts"):
            self.addCleanup(setattr, app, name, getattr(app, name))
        app.ranges.clear()
        app.ranges.update({"FireHOL level 1": listed("1.10.16.0/20"), "blocklist.de (reported attackers)": listed("138.0.0.1/32")})
        app.state["history"] = {}
        self.alerts = []
        app.send_alerts = self.alerts.extend

    def seen(self, *connections):
        """One look at the table: (remote address, local port, remote port), with SSH and the torrent port open."""
        any_ = ipaddress.ip_address("0.0.0.0")
        rows = [(any_, 22, any_, 0, "0A"), (any_, 6888, any_, 0, "0A")]
        rows += [(NAS, local, ipaddress.ip_address(ip), remote, "01") for ip, local, remote in connections]
        app.parse_proc = lambda path, v6: iter([] if v6 else rows)
        app.poll()
        return {ip: h["flag"] for ip, h in app.state["history"].items()}


class Flags(Connections):
    def test_a_torrent_peer_reported_as_attacker_is_normal(self):
        """That list is about who attacks others: calling one of them says nothing. Peers are often on it, also on port 443."""
        self.assertEqual(self.seen((ATTACKER, 40000, 51413)), {ATTACKER: []})
        self.assertEqual(self.seen((ATTACKER, 40001, 443)), {ATTACKER: []})
        self.assertEqual(self.alerts, [])

    def test_calling_a_hijacked_network_is_red(self):
        self.assertEqual(self.seen((HIJACKED, 40000, 443), (ANYONE, 40001, 443)), {HIJACKED: ["FireHOL level 1"], ANYONE: []})
        self.assertEqual([h["ip"] for h in self.alerts], [HIJACKED])

    def test_anyone_who_reaches_a_service_is_red(self):
        flags = self.seen((ANYONE, 22, 50000), (ATTACKER, 22, 50001), (HIJACKED, 22, 50002))
        self.assertEqual(flags[ANYONE], ["Inbound from the internet to SSH"])
        self.assertEqual(flags[ATTACKER], ["Inbound from the internet to SSH", "blocklist.de (reported attackers)"])
        self.assertEqual(flags[HIJACKED], ["FireHOL level 1", "Inbound from the internet to SSH"])
        self.assertEqual(len(self.alerts), 3)

    def test_on_the_torrent_port_anyone_may_connect(self):
        """Home would call it an intrusion, and an urgent one after three minutes."""
        self.assertEqual(self.seen((ANYONE, 6888, 50000), (ATTACKER, 6888, 50001), (HIJACKED, 6888, 50002)),
                         {ANYONE: [], ATTACKER: [], HIJACKED: []})
        self.assertEqual(self.alerts, [])

    def test_the_home_network_is_never_red(self):
        self.assertEqual(self.seen(("192.168.1.20", 22, 50000)), {"192.168.1.20": []})

    def test_one_alert_for_each_address(self):
        for _ in range(3):
            self.seen((HIJACKED, 40000, 443))
        self.assertEqual(len(self.alerts), 1)


class History(Connections):
    def test_stopping_saves_it(self):
        """The disks are only written every 15 minutes: an update must not lose the last ones."""
        path = os.path.join(app.DATA, "history.json")
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        self.seen((HIJACKED, 40000, 443))
        with self.assertRaises(SystemExit) as end:
            app.stop()
        self.assertFalse(end.exception.code)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), app.state["history"])


if __name__ == "__main__":
    unittest.main()
