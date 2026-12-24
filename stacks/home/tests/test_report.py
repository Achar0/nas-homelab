import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import report  # noqa: E402

NOW = 1_800_000_000
FINE = {"items": [], "sources_down": []}
CARD = {"title": "AdGuard is down", "detail": "It stopped answering.", "resolved": False}
QUIET = {"arrived": [], "downloading": []}


class Report(unittest.TestCase):
    def test_status(self):
        prom = {"free_bytes": 2.1e12, "free_ratio": 0.56, "mem_free_pct": 34.4, "drive_temp": {"sdb": 40, "sda": 38}}
        self.assertEqual(report.status(FINE, prom, 12.3, 1, NOW).splitlines(), [
            "🟢 Everything is working", "", "Free space: 2.1 TB (56%)", "Memory: 34% free", "Processor: 12% busy",
            "Disks: 38 °C, 40 °C", "Updates: 1 app has a newer version"])

    def test_status_says_why_the_disks_are_noisy(self):
        half_past_one = time.mktime((2026, 12, 25, 1, 28, 0, 0, 0, -1))
        work = {"work": "check", "done": 0.843, "ends": half_past_one}
        now = half_past_one - 2 * 3600
        self.assertIn("Checking the disks until about 01:30 (84% done). You can hear them, and the NAS is a bit slower.",
                      report.status(FINE, {"raid_work": work}, None, 0, now))
        self.assertEqual(report.disks(work, now), "Checking the disks until about 01:30")
        self.assertEqual(report.disks(work, half_past_one - 600), "Checking the disks, almost done")
        self.assertEqual(report.disks({**work, "ends": None}, now), "Checking the disks")
        self.assertEqual(report.disks({**work, "work": "resync"}, now), "Syncing the disks until about 01:30")
        self.assertEqual(report.disks({**work, "work": "recover"}, now), "Rebuilding the RAID until about 01:30")
        self.assertEqual(report.disks(work, now - 86400), "Checking the disks until about 01:30 on Friday")   # not the next 01:30
        self.assertIsNone(report.disks(None, now))

    def test_status_says_what_is_wrong_and_what_it_cannot_know(self):
        text = report.status({"items": [CARD, {**CARD, "resolved": True}], "sources_down": ["kuma"]}, None, None, 0, NOW)
        self.assertTrue(text.startswith("🔴 1 thing needs attention\n\nAdGuard is down\n"))
        self.assertIn("can't check whether the apps answer", text)
        self.assertNotIn("Everything is working", report.status({**FINE, "sources_down": ["prom"]}, None, None, 0, NOW))

    def test_services_put_the_broken_ones_first(self):
        rows = [("AdGuard", "adguard", True), ("Paperless", "paperless", True), ("Speedtest", "speed", False), ("Dockge", "dockge", True)]
        text = report.services(rows, {"paperless": "unhealthy"}, ["AdGuard DNS"]).splitlines()
        self.assertEqual(text, ["🔴 3 of 4 apps have a problem", "", "🔴 AdGuard: not answering", "🔴 Paperless: not working properly",
                                "🔴 Speedtest: stopped", "🟢 Dockge"])
        self.assertTrue(report.services(rows[:2], {}, []).startswith("🟢 All 2 apps are running"))

    def test_speed(self):
        text = report.speed(912e6, 290e6, 4.2, 930e6, NOW - 7200, NOW)
        self.assertIn("Download 912 Mb/s\nUpload 290 Mb/s\nPing 4 ms", text)
        self.assertIn("Tested 2 h ago", text)
        self.assertIn("No speed test", report.speed(None, None, None, None, None, NOW))

    def test_net_has_no_addresses(self):
        summary = {"live_internet": 250, "internet_24h": 16630, "flagged_24h": 5, "countries": [["China", 9], ["Italy", 2]]}
        text = report.net(summary)
        self.assertIn("16,630 different addresses", text)
        self.assertIn("5 on a list", text)
        self.assertIn("None of them suspicious", report.net({**summary, "flagged_24h": 0, "countries": []}))

    def test_dns(self):
        self.assertTrue(report.dns(200_000, 26_000, 0.0174, "ads.example").startswith("13% of the lookups"))
        self.assertIn("nothing to show", report.dns(None, None, None, None))

    def test_torrents(self):
        d = {"show": "Show", "ep": "E02", "progress": 0.62, "eta": 240, "stalled": False, "paused": False}
        text = report.torrents({"downloading": [d, {**d, "stalled": True, "eta": None}], "arrived": [{"show": "Film", "ep": "", "at": NOW - 60}]}, NOW)
        self.assertIn("⬇️ Show E02: 62%, 4 min left", text)
        self.assertIn("nobody is sending it", text)
        self.assertIn("• Film, 1 min ago", text)
        self.assertEqual(report.torrents(QUIET, NOW), "Nothing is downloading")

    def test_backups(self):
        rows = [{"name": "PC", "last": NOW - 9 * 86400, "late": True, "how": "Leave it on."}, {"name": "iPhone", "last": NOW - 5, "late": False, "how": "x"}]
        self.assertEqual(report.backups(rows, NOW), "🔴 PC: 9 days ago\nLeave it on.\n🟢 iPhone: just now")

    def test_morning(self):
        weather = {"now": {"temp": 3, "en": "Overcast"}, "tip": {"en": "Bring an umbrella"}}
        new = [{"show": "Show", "ep": f"E0{n}", "at": NOW - 3600} for n in range(1, 8)] + [{"show": "Old", "ep": "", "at": NOW - 100_000}]
        self.assertEqual(report.morning(FINE, {**QUIET, "arrived": new}, weather, NOW).splitlines(), [
            "Good morning.", "", "3 °C, overcast. Bring an umbrella", "🟢 Everything is working",
            "New: Show E01, Show E02, Show E03, Show E04, Show E05 and 2 more"])
        self.assertNotIn("New", report.morning(FINE, QUIET, None, NOW))
        busy = {"raid_work": {"work": "check", "done": 0.2, "ends": None}}   # the monthly check starts at night
        self.assertEqual(report.morning(FINE, QUIET, None, NOW, busy).splitlines()[-1], "Checking the disks")


if __name__ == "__main__":
    unittest.main()
