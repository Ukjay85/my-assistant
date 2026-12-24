import json
import unittest
import urllib.error
from unittest import mock

import core
import watch


def found(price, was=None, in_stock=True, currency="USD"):
    return watch.product("Thing", price, was, in_stock, currency)


class Deals(unittest.TestCase):
    def run_days(self, target, *days):
        w = watch.start("https://x.com/p", days[0], target, "d0")
        return w, [watch.update(w, a, f"d{n}") for n, a in enumerate(days[1:], 1)]

    def test_drop_tells_once_then_again_if_lower(self):
        _, told = self.run_days(None, found(20), found(20), found(15), found(15), found(12), found(20), found(15))
        self.assertEqual(told, [None, "deal", None, "deal", None, "deal"])

    def test_target(self):
        w, told = self.run_days(15, found(20), found(15))
        self.assertEqual(told, ["deal"])
        self.assertEqual(watch.reasons(w), ["target", "dropped"])

    def test_shop_sale_at_same_price(self):
        self.assertEqual(self.run_days(None, found(20), found(20, was=30))[1], ["deal"])

    def test_already_on_sale_when_added(self):
        self.assertEqual(self.run_days(None, found(20, was=30), found(20, was=30))[1], [None])

    def test_out_of_stock_waits_until_back(self):
        self.assertEqual(self.run_days(None, found(20), found(10, in_stock=False), found(10))[1], [None, "deal"])

    def test_price_rise_is_quiet(self):
        w, told = self.run_days(None, found(20), found(25), found(22))
        self.assertEqual(told, [None, "deal"])
        self.assertEqual(w["usual"], 25)

    def test_trouble_after_three_days(self):
        bad = watch.Unreadable("no")
        w, told = self.run_days(None, found(20), bad, bad, bad, bad)
        self.assertEqual(told, [None, None, "trouble", None])
        self.assertIsNone(watch.update(w, bad, "d4"))
        self.assertEqual((w["fails"], w["price"]), (4, 20))


class Reading(unittest.TestCase):
    def page(self, data):
        return '<title>T</title><script type="application/ld+json">' + json.dumps(data) + "</script>"

    def test_product_data(self):
        got = watch.from_html(self.page({"@graph": [{"@type": "BreadcrumbList"}, {
            "@type": ["Product"], "name": "Pellets &amp; more", "offers": {
                "price": "1,012.50", "priceCurrency": "USD", "availability": "https://schema.org/OutOfStock",
                "priceSpecification": [{"priceType": "https://schema.org/StrikethroughPrice", "price": 1500}]}}]}))
        self.assertEqual(got, {"title": "Pellets & more", "price": 1012.5, "was": 1500.0,
                               "in_stock": False, "currency": "USD"})

    def test_meta_and_nothing(self):
        got = watch.from_html('<meta property="og:title" content="A"><meta property="product:price:amount" content="9.99">')
        self.assertEqual((got["title"], got["price"]), ("A", 9.99))
        self.assertIsNone(watch.from_html("<title>Robot check</title><p>$5</p>"))
        self.assertIsNone(watch.from_html('<script type="application/ld+json">{bad</script>'))

    def test_shopify_sizes(self):
        data = {"title": "Resin", "variants": [
            {"id": 1, "title": "Big", "price": 5000, "compare_at_price": None, "available": True},
            {"id": 2, "title": "Small", "price": 1500, "compare_at_price": 2000, "available": True}]}
        with mock.patch.object(core, "fetch", return_value=(json.dumps(data), "")):
            self.assertEqual(watch.read("https://x.com/products/resin")["was"], 20)
            self.assertEqual(watch.read("https://x.com/products/resin?variant=1")["title"], "Resin (Big)")

    def test_problems_in_plain_words(self):
        for error, words in ((urllib.error.HTTPError("u", 403, "", {}, None), "blocks"),
                             (urllib.error.HTTPError("u", 404, "", {}, None), "no longer"),
                             (urllib.error.URLError("x"), "reached")):
            with mock.patch.object(core, "fetch", side_effect=error):
                with self.assertRaisesRegex(watch.Unreadable, words):
                    watch.read("https://x.com/item")

    def test_links(self):
        self.assertEqual(watch.clean_url(" x.com/p?a=1#top "), "https://x.com/p?a=1")
        for bad in ("", "pellets", "https://x.com/", "two words.com/x", "file:///c:/x.y"):
            self.assertRaises(ValueError, watch.clean_url, bad)


if __name__ == "__main__":
    unittest.main()
