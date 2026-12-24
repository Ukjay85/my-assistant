import unittest
import urllib.error
from unittest import mock

import core
import sites
import watch

HOME = ('<form method="post" action="/login"><input name="q"></form>'
        '<form action="/find"><input type="hidden" name="kind" value="all"><input type="search" name="term"></form>')
LIST = ('<a href="/p/1">Acrylic Sheet clear</a><a href="/p/2">Acrylic sheets black</a><a href="/p/3">Paint</a>'
        '<a href="https://ads.example/x">Acrylic sheet ad</a><a href="/find?term=more">Acrylic sheet page 2</a>')


class Sites(unittest.TestCase):
    def setUp(self):
        sites.known.clear()
        self.asked = []

    def fetch(self, url):
        self.asked.append(url)
        if "suggest.json" in url:
            raise urllib.error.HTTPError(url, 404, "", {}, None)
        return (LIST if "/find" in url else HOME), url

    def run_search(self, prices):
        def read_all(urls):
            return {u: watch.product("Acrylic Sheet", prices[u]) if prices.get(u) else watch.Unreadable("no") for u in urls}
        with mock.patch.object(core, "fetch", self.fetch), mock.patch.object(watch, "read_all", read_all):
            return core.search_site({"phrases": ["acrylic sheet"]}, "x.com")

    def test_uses_the_sites_own_search_box(self):
        _, _, hits, error = self.run_search({"https://x.com/p/1": 4, "https://x.com/p/2": 3})
        self.assertIsNone(error)
        self.assertEqual([(h["url"], h["price"]) for h in hits], [("https://x.com/p/1", 4), ("https://x.com/p/2", 3)])
        self.assertIn("https://x.com/find?term=acrylic+sheet&kind=all", self.asked)
        self.asked.clear()
        self.run_search({})
        self.assertNotIn("https://x.com", self.asked)  # remembered

    def test_links_without_prices_are_kept(self):
        hits = self.run_search({})[2]
        self.assertEqual([h["price"] for h in hits], [None, None])

    def test_never_sends_searches_to_another_site(self):
        with mock.patch.object(core, "fetch", return_value=('<form action="https://evil.example/s"><input name="q"></form>', "https://x.com")):
            self.assertTrue(all(a.startswith("https://x.com/") for a in sites.search_addresses("x.com")))

    def test_blocked_site_is_not_added(self):
        with mock.patch.object(core, "fetch", side_effect=urllib.error.HTTPError("u", 403, "", {}, None)):
            good, text, _ = sites.check("x.com", "wood")
        self.assertFalse(good)
        self.assertIn("blocks", text)

    def test_www_is_tried_when_the_short_address_fails(self):
        def one(item, site):
            return item, site, [], None if site.startswith("www.") else "no answer"
        with mock.patch.object(core, "search_site", one):
            self.assertEqual(sites.check("x.com", "wood")[::2], (True, "www.x.com"))

    def test_my_sites_join_and_are_marked(self):
        item = {"name": "a", "phrases": ["a"], "skip": [], "max_price": None, "sites": ["www.shop.com"]}

        def one(i, s):
            price = {"www.shop.com": 5, "mine.com": 3}[s]
            hit = {"title": "a", "price": price, "in_stock": True}
            return i, s, [dict(hit, url=s), dict(hit, url=s + "2", price=None)], None
        with mock.patch.object(core, "search_site", one):
            rows, _ = core.look_up(item, ["shop.com", "mine.com"])
            self.assertEqual([(r["shop"], r["price"], r["mine"]) for r in rows],
                             [("mine.com", 3, True), ("shop.com", 5, True), ("shop.com", None, True), ("mine.com", None, True)][:2]
                             + sorted([("shop.com", None, True), ("mine.com", None, True)], reverse=True))
            self.assertEqual([r["shop"] for r in core.look_up(item)[0]], ["shop.com"])
        self.assertEqual(len(core.compare({}, rows, "d1")[0]), 4)


if __name__ == "__main__":
    unittest.main()
