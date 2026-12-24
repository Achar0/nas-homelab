import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import attention  # noqa: E402

NOW = 1_800_000_000
EMPTY = {"netwatch": None, "kuma": None, "prom": None, "restarts": None, "broken": None, "stuck": None, "episodes": None, "backups": None}


def run(inputs, state=None, now=NOW, rules=attention.DEFAULT_RULES):
    state = {} if state is None else state
    items, urgent, pushes = attention.evaluate({**EMPTY, **inputs}, state, now, rules)
    return items, urgent, pushes, state


def nw_item(ip, first, flag, direction="in", live=True, last=None):
    return {"ip": ip, "scope": "internet", "first": first, "last": last or NOW, "live": live,
            "flag": flag, "dir": direction, "services": ["SSH"], "geo": {"city": "X", "country": "NL"}}


def nw(*items):
    return {"items": list(items)}


PROM_OK = {"md_active": 2, "md_required": 2, "smart_status": {"sda": 1, "sdb": 1}, "drive_temp": {"sda": 40},
           "free_ratio": 0.7, "speed_last": 900e6, "speed_median": 920e6}


def by_id(items, prefix):
    hits = [i for i in items if i["id"].startswith(prefix)]
    assert len(hits) == 1, (prefix, items)
    return hits[0]


class Intrusion(unittest.TestCase):
    def test_intrusion_needs_3_minutes(self):
        state = {}
        attack = {"netwatch": nw(nw_item("203.0.113.7", NOW - 5 * 3600, ["Inbound from the internet to SSH"]))}
        items, urgent, pushes, _ = run(attack, state, NOW)        # old Netwatch 'first' must not count
        self.assertEqual(by_id(items, "intrusion:").get("level"), "normal")
        self.assertIsNone(urgent)
        self.assertEqual(pushes, [])
        run(attack, state, NOW + 120)
        items, urgent, pushes, _ = run(attack, state, NOW + 190)
        self.assertEqual(by_id(items, "intrusion:")["level"], "urgent")
        self.assertEqual(urgent["id"], "intrusion:203.0.113.7")
        self.assertEqual(len(pushes), 1)

    def test_single_sighting_never_escalates(self):
        state = {}
        once = {"netwatch": nw(nw_item("203.0.113.7", NOW, ["Inbound from the internet to SSH"]))}
        gone = {"netwatch": nw(nw_item("203.0.113.7", NOW, ["Inbound from the internet to SSH"], live=False, last=NOW))}
        run(once, state, NOW)
        for t in (60, 120, 180, 240):
            items, urgent, pushes, _ = run(gone, state, NOW + t)
            self.assertIsNone(urgent, t)
            self.assertEqual(pushes, [], t)
            self.assertEqual(by_id(items, "intrusion:")["level"], "normal")

    def test_outgoing_flag_is_normal(self):
        items, urgent, _, _ = run({"netwatch": nw(nw_item("198.51.100.9", NOW - 3600, ["On blocklist.de"], direction="out"))})
        self.assertEqual(by_id(items, "flagged-out:")["level"], "normal")
        self.assertIsNone(urgent)

    def test_old_netwatch_entry_not_active(self):
        old = nw_item("203.0.113.7", NOW - 7200, ["Inbound from the internet to SSH"], live=False, last=NOW - 3000)
        items, _, _, _ = run({"netwatch": nw(old)})
        self.assertEqual(items, [])


class WhatToDo(unittest.TestCase):
    """Every alert says what happened in plain words and opens the app where it can be fixed."""
    def down(self, name):
        return by_id(run({"kuma": {name: 0}})[0], "kuma-down:")

    def test_down_service_opens_dockge_to_restart_it(self):
        it = self.down("AdGuard")
        self.assertEqual((it["title"], it["app"]), ("AdGuard is down", "dockge"))
        self.assertIn("restart", it["detail"].lower())

    def test_ugos_apps_and_dockge_itself_open_ugos(self):
        for name in ("qBittorrent", "Theater", "Dockge"):   # Dockge doesn't manage these
            self.assertEqual(self.down(name)["app"], "ugos", name)

    def test_drives_have_the_names_mission_control_uses(self):
        items, *_ = run({"prom": {**PROM_OK, "smart_status": {"sda": 0, "nvme0": 0}, "drive_temp": {"sdb": 61, "sdz": 61}}})
        titles = {i["title"] for i in items}
        self.assertEqual(titles, {"Disk 1 is failing", "NVMe is failing", "Disk 2 is running hot", "Drive sdz is running hot"})

    def test_raid_says_the_files_are_still_there(self):
        it = by_id(run({"prom": {**PROM_OK, "md_active": 1}})[0], "raid")
        self.assertIn("1 of 2 drives", it["detail"])
        self.assertIn("still there", it["detail"])
        self.assertEqual(it["app"], "ugos")

    def test_low_space_opens_the_files(self):
        it = by_id(run({"prom": {**PROM_OK, "free_ratio": 0.12}})[0], "space")
        self.assertIn("12%", it["detail"])
        self.assertEqual(it["app"], "ugos")


class Kuma(unittest.TestCase):
    def test_kuma_down_2_minutes_urgent(self):
        state = {}
        items, urgent, _, _ = run({"kuma": {"AdGuard": 0}}, state, NOW)
        self.assertEqual(by_id(items, "kuma-down:AdGuard")["level"], "normal")
        self.assertIsNone(urgent)
        items, urgent, pushes, _ = run({"kuma": {"AdGuard": 0}}, state, NOW + 130)
        self.assertEqual(by_id(items, "kuma-down:AdGuard")["level"], "urgent")
        self.assertEqual(urgent["id"], "kuma-down:AdGuard")
        self.assertEqual(len(pushes), 1)

    def test_kuma_recovered_is_normal_resolved(self):
        state = {}
        run({"kuma": {"AdGuard": 0}}, state, NOW)
        items, urgent, _, _ = run({"kuma": {"AdGuard": 1}}, state, NOW + 40)
        it = by_id(items, "kuma-down:AdGuard")
        self.assertTrue(it["resolved"])
        self.assertEqual(it["level"], "normal")
        self.assertIsNone(urgent)


    def test_pending_neither_raises_nor_resolves(self):
        self.assertEqual(run({"kuma": {"AdGuard": 2}})[0], [])        # still retrying: not down yet
        state = {}
        run({"kuma": {"AdGuard": 0}}, state, NOW)
        items, _, _, _ = run({"kuma": {"AdGuard": 2}}, state, NOW + 60)   # Kuma restarted: not proof that it works
        self.assertFalse(by_id(items, "kuma-down:AdGuard")["resolved"])
        items, _, _, _ = run({"kuma": {"AdGuard": 1}}, state, NOW + 120)
        self.assertTrue(by_id(items, "kuma-down:AdGuard")["resolved"])


class LostSource(unittest.TestCase):
    """A source that never answers again can't resolve its alerts: they expire after a week."""
    DAY = 86400

    def test_expires_after_a_week_without_the_source(self):
        state = {}
        run({"kuma": {"AdGuard": 0}}, state, NOW)
        self.assertEqual(len(run({}, state, NOW + 6 * self.DAY)[0]), 1)
        self.assertEqual(run({}, state, NOW + 8 * self.DAY)[0], [])

    def test_a_reading_restarts_the_week(self):
        state = {}
        run({"kuma": {"AdGuard": 0}}, state, NOW)
        run({"kuma": {"AdGuard": 0}}, state, NOW + 6 * self.DAY)
        self.assertEqual(len(run({}, state, NOW + 8 * self.DAY)[0]), 1)

    def test_incidents_saved_before_this_rule_get_a_full_week(self):
        state = {}
        run({"kuma": {"AdGuard": 0}}, state, NOW)
        del state["incidents"]["kuma-down:AdGuard"]["src_seen"]
        self.assertEqual(len(run({}, state, NOW + 30 * self.DAY)[0]), 1)
        self.assertEqual(run({}, state, NOW + 38 * self.DAY)[0], [])

    def test_a_failing_drive_never_expires(self):
        state = {}
        run({"prom": {**PROM_OK, "md_active": 1}}, state, NOW)
        self.assertEqual(run({}, state, NOW + 60 * self.DAY)[1]["id"], "raid")


class Prom(unittest.TestCase):
    def test_raid_degraded_urgent(self):
        items, urgent, _, _ = run({"prom": {**PROM_OK, "md_active": 1}})
        self.assertEqual(urgent["id"], "raid")

    def test_smart_fail_urgent(self):
        _, urgent, _, _ = run({"prom": {**PROM_OK, "smart_status": {"sda": 0, "sdb": 1}}})
        self.assertEqual(urgent["id"], "smart:sda")

    def test_free_space_low_normal(self):
        items, urgent, _, _ = run({"prom": {**PROM_OK, "free_ratio": 0.1}})
        self.assertEqual(by_id(items, "space")["level"], "normal")
        self.assertIsNone(urgent)

    def test_slow_speedtest_normal(self):
        items, _, _, _ = run({"prom": {**PROM_OK, "speed_last": 300e6}})
        self.assertEqual(by_id(items, "speed")["level"], "normal")

    def test_hot_drive_normal(self):
        items, _, _, _ = run({"prom": {**PROM_OK, "drive_temp": {"sda": 53}}})
        self.assertEqual(by_id(items, "hot:sda")["level"], "normal")

    def test_all_fine_is_quiet(self):
        items, urgent, pushes, _ = run({"prom": PROM_OK, "kuma": {"AdGuard": 1}, "netwatch": nw(), "restarts": {}, "stuck": [], "backups": {}})
        self.assertEqual((items, urgent, pushes), ([], None, []))


class Other(unittest.TestCase):
    def test_restart_loop_urgent(self):
        _, urgent, _, _ = run({"restarts": {"adguardhome": 3, "glances": 1}})
        self.assertEqual(urgent["id"], "restarts:adguardhome")

    def download(self, **kw):
        return {"show": "Frieren", "ep": "S02E06", "progress": 0.42, "stalled": True, "idle_since": NOW - 13 * 3600, **kw}

    def test_stuck_download_after_12_hours(self):
        items, _, pushes, _ = run({"stuck": [self.download()]})
        self.assertEqual(by_id(items, "stuck:Frieren S02E06")["level"], "normal")
        self.assertIn("42%", items[0]["detail"])
        self.assertEqual(pushes, [])
        for fine in (self.download(idle_since=NOW - 11 * 3600), self.download(stalled=False), self.download(idle_since=None)):
            self.assertEqual(run({"stuck": [fine]})[0], [])

    def test_a_stopped_app_can_be_restarted_from_its_card(self):
        apps = [{"container": "dockge-5001", "name": "Dockge", "why": "stopped"}, {"container": "caddy", "name": "caddy", "why": "unhealthy"}]
        items, urgent, _, _ = run({"broken": apps})
        self.assertEqual({i["title"] for i in items}, {"Dockge has stopped", "caddy isn't working properly"})
        self.assertIsNone(urgent)
        self.assertEqual(attention.restartable(by_id(items, "stopped:"), [{"id": "dockge", "name": "Dockge", "container": "dockge-5001"}]), "dockge")

    def test_one_card_when_kuma_noticed_it_too(self):
        items, _, _, _ = run({"kuma": {"AdGuard": 0}, "broken": [{"container": "adguardhome-8080", "name": "AdGuard Home", "why": "stopped"}]})
        self.assertEqual([i["title"] for i in items], ["AdGuard is down"])

    def test_late_backups(self):
        marks = {"iphone": NOW - 9 * 86400, "pc": NOW - 6 * 86400, "documents": NOW - 4 * 86400, "disks": NOW - 101 * 86400}
        items, urgent, pushes, _ = run({"backups": marks})
        self.assertEqual({i["title"] for i in items}, {"iPhone: no backup for 9 days", "Documents: no backup for 4 days", "Time to check the disks"})
        self.assertIsNone(urgent)
        self.assertEqual(pushes, [])
        items, _, _, _ = run({"backups": {}})   # never set up: nothing to say
        self.assertEqual(items, [])


class Memory(unittest.TestCase):
    LOW = {"prom": {**PROM_OK, "mem_free_pct": 4.8, "mem_top": ("qBittorrent", 3.645e9, "qbittorrent-app-1")}}

    def test_low_memory_names_the_biggest_app(self):
        items, urgent, _, _ = run(self.LOW)
        self.assertEqual(items[0]["title"], "The NAS is running out of memory")
        self.assertIn("5% left", items[0]["detail"])
        self.assertIn("qBittorrent uses the most: 3.6 GB", items[0]["detail"])
        self.assertIsNone(urgent)   # a short peak is not an emergency

    def test_urgent_after_two_minutes(self):
        state = {}
        run(self.LOW, state, NOW)
        _, urgent, pushes, _ = run(self.LOW, state, NOW + 120)
        self.assertEqual(urgent["id"], "memory")
        self.assertEqual(len(pushes), 1)

    def test_normal_use_is_quiet_and_an_unknown_app_is_fine(self):
        self.assertEqual(run({"prom": {**PROM_OK, "mem_free_pct": 23.6}})[0], [])
        self.assertNotIn("uses the most", run({"prom": {**PROM_OK, "mem_free_pct": 5, "mem_top": None}})[0][0]["detail"])


class Restartable(unittest.TestCase):
    SERVICES = [{"id": i, "name": n, "container": c} for i, n, c in (
        ("home", "Home", "home-3001"), ("mission", "Mission Control", "mc-web-8800"), ("adguard", "AdGuard", "adguardhome-8080"),
        ("qbittorrent", "qBittorrent", "qbittorrent-app-1"), ("ugos", "UGOS", None))]

    def ask(self, cid, resolved=False, container=None):
        return attention.restartable({"id": cid, "resolved": resolved, "container": container}, self.SERVICES)

    def test_the_monitor_name_leads_to_the_app(self):
        self.assertEqual(self.ask("kuma-down:DNS (AdGuard)"), "adguard")
        self.assertEqual(self.ask("kuma-down:Mission Control"), "mission")
        self.assertEqual(self.ask("memory", container="qbittorrent-app-1"), "qbittorrent")

    def test_nothing_to_restart(self):
        self.assertIsNone(self.ask("kuma-down:Home"))        # it couldn't answer
        self.assertIsNone(self.ask("kuma-down:Theater"))
        self.assertIsNone(self.ask("kuma-down:UGOS"))
        self.assertIsNone(self.ask("kuma-down:AdGuard", resolved=True))
        self.assertIsNone(self.ask("space"))
        self.assertIsNone(self.ask("memory"))


class Lifecycle(unittest.TestCase):
    def test_auto_resolve_kept_24h(self):
        state = {}
        run({"prom": {**PROM_OK, "free_ratio": 0.1}}, state, NOW)
        items, _, _, _ = run({"prom": PROM_OK}, state, NOW + 60)
        self.assertTrue(by_id(items, "space")["resolved"])
        items, _, _, _ = run({"prom": PROM_OK}, state, NOW + 23 * 3600)
        self.assertTrue(by_id(items, "space")["resolved"])
        items, _, _, _ = run({"prom": PROM_OK}, state, NOW + 25 * 3600)
        self.assertEqual(items, [])

    def test_push_once_per_incident(self):
        state = {}
        bad = {"prom": {**PROM_OK, "md_active": 1}}
        _, _, p1, _ = run(bad, state, NOW)
        _, _, p2, _ = run(bad, state, NOW + 30)
        _, _, p3, _ = run(bad, state, NOW + 60)
        self.assertEqual((len(p1), len(p2), len(p3)), (1, 0, 0))

    def test_reoccurrence_alerts_again(self):
        state = {}
        bad, good = {"prom": {**PROM_OK, "md_active": 1}}, {"prom": PROM_OK}
        run(bad, state, NOW)
        attention.ack(state, "raid")
        _, urgent, _, _ = run(good, state, NOW + 60)
        self.assertIsNone(urgent)
        _, urgent, pushes, _ = run(bad, state, NOW + 120)
        self.assertEqual(urgent["id"], "raid")       # the takeover comes back at once
        self.assertEqual(pushes, [])                 # but the phone isn't buzzed again within the hour
        run(good, state, NOW + 180)
        _, urgent, pushes, _ = run(bad, state, NOW + 2 * 3600)
        self.assertEqual(urgent["id"], "raid")
        self.assertEqual(len(pushes), 1)             # an hour later it pushes again

    def test_dismissed_hidden(self):
        state = {}
        run({"prom": {**PROM_OK, "free_ratio": 0.1}}, state, NOW)
        self.assertTrue(attention.dismiss(state, "space"))
        items, _, _, _ = run({"prom": {**PROM_OK, "free_ratio": 0.1}}, state, NOW + 30)
        self.assertEqual(items, [])
        self.assertFalse(attention.dismiss(state, "no-such-id"))

    def test_acked_urgent_not_shown_as_takeover(self):
        state = {}
        run({"prom": {**PROM_OK, "md_active": 1}}, state, NOW)
        self.assertTrue(attention.ack(state, "raid"))
        items, urgent, _, _ = run({"prom": {**PROM_OK, "md_active": 1}}, state, NOW + 30)
        self.assertIsNone(urgent)
        self.assertEqual(by_id(items, "raid")["level"], "urgent")   # still pinned until it resolves

    def test_dismissed_then_escalates_shows_takeover(self):
        state = {}
        run({"kuma": {"AdGuard": 0}}, state, NOW)
        attention.dismiss(state, "kuma-down:AdGuard")
        items, urgent, pushes, _ = run({"kuma": {"AdGuard": 0}}, state, NOW + 130)
        self.assertEqual(urgent["id"], "kuma-down:AdGuard")
        self.assertEqual(len(pushes), 1)

    def test_flapping_pushes_once_per_hour(self):
        state, sent = {}, 0
        t = NOW
        for _ in range(5):          # down 2.5 min, up 30 s, repeat
            run({"kuma": {"AdGuard": 0}}, state, t)
            _, _, p, _ = run({"kuma": {"AdGuard": 0}}, state, t + 150)
            sent += len(p)
            run({"kuma": {"AdGuard": 1}}, state, t + 160)
            t += 180
        self.assertEqual(sent, 1)

    def test_global_push_cap(self):
        state = {}
        many = {"restarts": {f"c{i}": 5 for i in range(15)}}
        _, _, pushes, _ = run(many, state, NOW)
        self.assertEqual(len(pushes), attention.PUSH_CAP_PER_HOUR)

    def test_missing_source_skipped(self):
        state = {}
        run({"prom": {**PROM_OK, "free_ratio": 0.1}}, state, NOW)
        items, _, _, _ = run({"prom": None, "kuma": None}, state, NOW + 30)
        self.assertFalse(by_id(items, "space")["resolved"])   # unknown, not "fixed"

    def test_priority_order_and_acked_flag(self):
        state = {}
        inputs = {"prom": {**PROM_OK, "free_ratio": 0.1, "md_active": 1, "smart_status": {"sda": 0, "sdb": 1}}}
        run(inputs, state, NOW)
        attention.ack(state, "raid")
        items, urgent, _, _ = run(inputs, state, NOW + 30)
        self.assertEqual([i["id"] for i in items], ["smart:sda", "raid", "space"])   # urgent, urgent acked, normal
        self.assertEqual([i["acked"] for i in items], [False, True, False])
        self.assertEqual(urgent["id"], "smart:sda")

    def test_urgent_sorted_first(self):
        items, _, _, _ = run({"prom": {**PROM_OK, "free_ratio": 0.1, "md_active": 1}})
        self.assertEqual(items[0]["id"], "raid")


class FollowsTheRules(unittest.TestCase):
    def rules(self, **kw):
        return {**attention.DEFAULT_RULES, **kw}

    def ids(self, inputs, **kw):
        active, _ = attention.conditions({**EMPTY, **inputs}, NOW, self.rules(**kw))
        return set(active)

    def test_defaults_are_todays_numbers(self):
        self.assertEqual(attention.DEFAULT_RULES, {"free_pct": 15, "service_down_min": 2, "intrusion_min": 3, "hot_c": 50, "slow_pct": 50})

    def test_free_space_follows_rule(self):
        p = {"prom": {**PROM_OK, "free_ratio": 0.18}}
        self.assertNotIn("space", self.ids(p, free_pct=15))
        self.assertIn("space", self.ids(p, free_pct=20))

    def test_hot_follows_rule(self):
        p = {"prom": {**PROM_OK, "drive_temp": {"sda": 55}}}
        self.assertIn("hot:sda", self.ids(p, hot_c=50))
        self.assertNotIn("hot:sda", self.ids(p, hot_c=60))

    def test_slow_follows_rule(self):
        p = {"prom": {**PROM_OK, "speed_last": 600e6, "speed_median": 1000e6}}
        self.assertNotIn("speed", self.ids(p, slow_pct=50))
        self.assertIn("speed", self.ids(p, slow_pct=70))

    def urgent_after(self, inputs, seconds, **kw):
        state = {}
        run(inputs, state, NOW, self.rules(**kw))
        _, urgent, _, _ = run(inputs, state, NOW + seconds, self.rules(**kw))
        return urgent

    def test_service_down_urgent_after_follows_rule(self):
        down = {"kuma": {"AdGuard": 0}}
        self.assertIsNone(self.urgent_after(down, 60, service_down_min=2))
        self.assertIsNotNone(self.urgent_after(down, 60, service_down_min=1))

    def test_intrusion_urgent_after_follows_rule(self):
        attack = {"netwatch": nw(nw_item("203.0.113.7", NOW, ["Inbound from the internet to SSH"]))}
        self.assertIsNone(self.urgent_after(attack, 60, intrusion_min=3))
        self.assertIsNotNone(self.urgent_after(attack, 60, intrusion_min=1))



class DiskCheck(unittest.TestCase):
    def cards(self, state=None, **more):
        return run({"prom": {**PROM_OK, **more}}, state)

    def test_nothing_found(self):
        self.assertEqual(self.cards(disk_errors=0.0, raid_differs=0)[0], [])
        self.assertEqual(self.cards(disk_errors=None, raid_differs=None)[0], [])

    def test_damaged_files_are_urgent_and_more_of_them_is_news(self):
        items, urgent, pushes, state = self.cards(disk_errors=1.0)
        self.assertEqual((urgent["title"], len(pushes)), ("Some files are damaged", 1))
        self.assertIn("1 time.", items[0]["detail"])
        attention.dismiss(state, "damage:1")
        self.assertEqual(self.cards(state, disk_errors=1.0)[0], [])
        self.assertEqual(self.cards(state, disk_errors=3.0)[1]["id"], "damage:3")

    def test_disks_that_differ_are_a_warning(self):
        items, urgent, _, _ = self.cards(raid_differs=256)
        self.assertEqual((items[0]["id"], items[0]["level"], urgent), ("raid-differs", "normal", None))
        self.assertIn("128 KB", items[0]["detail"])


class Episodes(unittest.TestCase):
    FINE = {"missing": [], "looked": NOW - 600, "failing": []}

    def cards(self, state=None, now=NOW, **more):
        return run({"episodes": {**self.FINE, **more}}, state, now)

    def test_nothing_to_say(self):
        self.assertEqual(self.cards()[0], [])

    def test_a_missing_episode_is_a_warning_with_a_restart(self):
        items, urgent, pushes, state = self.cards(missing=[{"name": "Sample Show E02", "since": NOW - 7 * 3600}])
        card = by_id(items, "episode:")
        self.assertEqual((card["level"], card["app"], card["since"]), ("normal", "autobangumi", NOW - 7 * 3600))
        self.assertIn("Sample Show E02", card["detail"])
        self.assertEqual((urgent, pushes), (None, []))
        services = [{"id": "autobangumi", "name": "AutoBangumi", "container": "autobangumi-7892"}]
        self.assertEqual(attention.restartable(card, services), "autobangumi")
        self.assertTrue(by_id(self.cards(state)[0], "episode:")["resolved"])

    def test_when_autobangumi_stops_looking_only_that_is_said(self):
        items = self.cards(looked=NOW - 8 * 3600, missing=[{"name": "Sample Show E02", "since": NOW}], failing=["feeds.example"])[0]
        self.assertEqual([i["id"] for i in items], ["episodes-stopped"])
        self.assertIn("8 hours", items[0]["detail"])

    def test_a_feed_that_does_not_answer(self):
        self.assertIn("feeds.example", by_id(self.cards(failing=["feeds.example"])[0], "episodes-feed:")["detail"])

    def test_unknown_changes_nothing(self):
        state = self.cards(failing=["feeds.example"])[3]
        self.assertFalse(run({}, state)[0][0]["resolved"])


if __name__ == "__main__":
    unittest.main()
