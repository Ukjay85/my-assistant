import copy
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

import core


def task(**kw):
    t = {"name": "T", "days": list(range(7)), "date": None, "start": "09:00",
         "end": "10:00", "every": 15, "on": True, "done_on": None, "snooze": None,
         "last": "2026-01-01T00:00:00"}
    t.update(kw)
    return t


def when(text):
    return datetime.fromisoformat("2026-12-28T" + text)  # a Monday


def fired(t, start, end):
    now, out = start, []
    while now <= end:
        if core.is_due(t, now):
            core.mark_reminded(t, now)
            out.append(now.strftime("%H:%M"))
        now += timedelta(seconds=30)
    return out


class Reminders(unittest.TestCase):
    def test_every_15_minutes(self):
        self.assertEqual(fired(task(), when("08:00"), when("12:00")),
                         ["09:00", "09:15", "09:30", "09:45", "10:00"])

    def test_once(self):
        self.assertEqual(fired(task(every=0), when("08:00"), when("12:00")), ["09:00"])

    def test_wrong_day_off_and_done(self):
        for t in (task(days=[1]), task(on=False), task(done_on="2026-12-28"),
                  task(date="2026-12-29")):
            self.assertEqual(fired(t, when("08:00"), when("12:00")), [])

    def test_done_lasts_until_tomorrow(self):
        t = task(every=5, end="17:00", start="13:17")
        self.assertEqual(fired(t, when("13:00"), when("13:25")), ["13:17", "13:22"])
        t.update(done_on="2026-12-28", snooze=None)
        self.assertEqual(fired(t, when("13:25"), when("23:59")), [])
        tomorrow = when("13:00") + timedelta(days=1)
        self.assertEqual(fired(t, tomorrow, tomorrow + timedelta(minutes=20)), ["13:17"])

    def test_waking_late_reminds_once(self):
        self.assertEqual(fired(task(), when("09:50"), when("09:55")), ["09:50"])

    def test_snooze_replaces_normal_times(self):
        t = task(last=when("09:00").isoformat(), snooze=when("09:20").isoformat())
        self.assertEqual(fired(t, when("09:01"), when("09:40")), ["09:20", "09:30"])

    def test_next_time(self):
        self.assertEqual(core.next_time(task(), when("09:15")), when("09:30"))
        self.assertEqual(core.next_time(task(), when("10:00")), when("09:00") + timedelta(days=1))
        self.assertEqual(core.next_time(task(days=[0]), when("11:00")), when("09:00") + timedelta(days=7))
        self.assertIsNone(core.next_time(task(date="2026-12-27"), when("08:00")))

    def test_times(self):
        for text, want in (("9am", "09:00"), ("12 am", "00:00"), ("2:30 PM", "14:30"), ("14:05", "14:05")):
            self.assertEqual(core.parse_time(text), want)
        for bad in ("25:00", "13pm", "soon", "9:75"):
            self.assertRaises(ValueError, core.parse_time, bad)


class Search(unittest.TestCase):
    item = {"name": "Wood", "phrases": ["wood blocks"], "skip": ["toy"], "max_price": 20, "sites": ["x.com"]}

    def hit(self, price, title="Wood block", url="https://x.com/a"):
        return {"title": title, "url": url, "price": price, "in_stock": True}

    def test_once_a_day(self):
        d = copy.deepcopy(core.DEFAULTS)
        self.assertFalse(core.search_due(d, when("08:59")))
        self.assertTrue(core.search_due(d, when("13:00")))
        d["last_search"] = "2026-12-28"
        self.assertFalse(core.search_due(d, when("13:00")))

    def test_merge(self):
        d = copy.deepcopy(core.DEFAULTS)
        hits = [self.hit(10), self.hit(10), self.hit(99, url="https://x.com/b"),
                self.hit(5, "Toy wood block", "https://x.com/c"),
                self.hit(0, url="https://x.com/video")]
        self.assertEqual(core.merge(d, [(self.item, "x.com", hits, None)], "d1"), (1, 0))
        self.assertEqual(core.merge(d, [(self.item, "x.com", [self.hit(8)], None)], "d2"), (0, 1))
        f = d["finds"]["Wood|https://x.com/a"]
        self.assertEqual((f["first"], f["was"], f["price"]), ("d1", 10, 8))

    def test_look_up_from_just_a_name(self):
        def shop(site, phrase):
            self.assertEqual(phrase, "wood blocks")
            return [self.hit(9, url="https://" + site + "/a"), self.hit(1, "Paint"),
                    self.hit(3, url="https://same/b"), dict(self.hit(2, url="https://same/c"), in_stock=False)]
        with mock.patch.object(core, "from_shop", shop):
            got, failed = core.look_up(core.simple_item("wood blocks 2 inch", copy.deepcopy(core.DEFAULTS)))
        self.assertEqual([g["price"] for g in got], [3] + [9] * 13)
        self.assertEqual(failed, [])

    def test_only_product_words_are_searched(self):
        for text, want in (("10 x10 acrylic sheet for molding", "acrylic sheet"), ('12" x 12" x 1/8" plywood', "plywood"),
                           ("moldable plastic pellets 1 lb", "moldable plastic pellets"), ("2x4 lumber", "lumber"),
                           ("Worbla", "Worbla"), ("65D resin", "65D resin"), ("10x10", "10x10")):
            self.assertEqual(core.without_size(text), want)

    def test_older_searches_are_refreshed_once(self):
        d = copy.deepcopy(core.DEFAULTS)
        d["items"].append({"name": "10 x10 acrylic for molds", "phrases": ["10 x10 acrylic for molds"],
                           "sites": ["a.com"], "strict": True})
        d["shops_added"] = 0
        core.refresh_searches(d)
        self.assertEqual(d["items"][-1]["phrases"], ["acrylic"])
        self.assertEqual(d["items"][-1]["sites"], ["a.com"] + core.MORE_SHOPS)
        d["items"][-1]["sites"] = ["a.com"]
        core.refresh_searches(d)
        self.assertEqual(d["items"][-1]["sites"], ["a.com"])

    def test_searches_are_remembered(self):
        d = copy.deepcopy(core.DEFAULTS)
        first = core.add_search(d, "Dowels")
        self.assertIs(core.add_search(d, "dowels"), first)
        for n in range(20):
            core.add_search(d, f"thing {n}")
        names = [i["name"] for i in d["items"]]
        self.assertEqual(names[0], "thing 19")
        self.assertEqual(len(names), core.KEEP + 2)
        self.assertEqual(names[-2:], ["Plastic for molding", "Wood pieces"])

    def test_changes_since_last_time(self):
        def rows(**prices):
            return [{"shop": "s", "title": t, "price": p} for t, p in prices.items()]
        item = {}
        self.assertEqual(core.compare(item, rows(a=5, b=5), "d1"), (["", ""], None))
        want = (["Cheaper, was $5.00", "Went up, was $5.00", "New"], "d1")
        self.assertEqual(core.compare(item, rows(a=4, b=6, c=1), "d2"), want)
        self.assertEqual(core.compare(item, rows(a=4, b=6, c=1), "d2"), want)  # again the same day
        core.compare(item, [], "d3")
        self.assertEqual(core.compare(item, rows(a=4, z=1), "d4"), (["", "New"], "d2"))
        self.assertEqual(core.compare(item, rows(q=4), "d5"), ([""], None))

    def test_page_links(self):
        page = ('<a href="/p1">Wood Block set <b>$4.50</b></a><a href="/p2">Paint</a>'
                '<a href="javascript:wood blocks">wood blocks</a>')
        with mock.patch.object(core, "fetch", return_value=(page, "https://x.com/list")):
            got = core.from_page("https://x.com/list", ["wood blocks"])
        self.assertEqual([(g["url"], g["price"]) for g in got], [("https://x.com/p1", 4.5)])


class Saving(unittest.TestCase):
    def test_round_trip_and_damage(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            data, _ = core.load(p)
            data["tasks"].append(task(name="Café"))
            core.save(p, data)
            self.assertEqual(core.load(p), (data, None))
            with open(p, "w") as f:
                f.write("{broken")
            data, warning = core.load(p)
            self.assertEqual(data["tasks"], [])
            self.assertIn("kept as", warning)
            self.assertEqual(len(os.listdir(d)), 1)


if __name__ == "__main__":
    unittest.main()
