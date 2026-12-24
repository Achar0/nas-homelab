import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backups  # noqa: E402

NOW = 1_800_000_000


class Backups(unittest.TestCase):
    def test_the_time_of_the_mark_is_the_answer(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "pc")
            open(path, "w").close()
            os.utime(path, (NOW, NOW))
            self.assertEqual(backups.read({"pc": path, "disks": os.path.join(d, "none")}), {"pc": NOW})

    def test_view_keeps_the_order_and_says_what_is_late(self):
        rows = backups.view({"disks": NOW - 39 * 86400, "iphone": NOW - 8 * 86400, "pc": NOW - 100}, NOW)
        self.assertEqual([(r["id"], r["late"]) for r in rows], [("iphone", True), ("pc", False), ("disks", False)])
        self.assertEqual(backups.view({}, NOW), [])
        self.assertEqual(backups.view(None, NOW), [])


if __name__ == "__main__":
    unittest.main()
