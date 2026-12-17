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
        v = desk.view({"items": []}, None, 1797528912.7)
        self.assertEqual(v, {"status": {"ok": True, "items": []}, "weather": None, "now": 1797528912})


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
