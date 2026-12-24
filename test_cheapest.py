import unittest
from unittest import mock

import cheapest as c
import core


def row(title, price, delivery=None, token=None, **kw):
    return dict({"title": title, "extracted_price": price, "price": f"${price}", "source": "S" + title[-1],
                 "delivery": delivery, "immersive_product_page_token": token, "product_link": "https://g/x"}, **kw)


class Cheapest(unittest.TestCase):
    def test_shipping_text(self):
        for text, price, want in [
                ("Free next-day delivery", 5, 0), ("+ $6.99", 5, 6.99), ("$5.99 delivery by Fri", 5, 5.99),
                ("Free delivery on $35+", 10, None), ("Free delivery on $35+", 40, 0),
                ("Free shipping on orders over $50", 10, None), ("$4 delivery, free over $35", 10, None),
                ("Free 30-day returns", 5, None), ("Free pickup today", 5, None), ("", 5, None), (None, 5, None),
                ("Free delivery · Free 90-day returns", 5, 0), ("$1,200.50 freight", 5, 1200.5)]:
            self.assertEqual(c.shipping_cost(text, price), want, text)

    def test_matches(self):
        q = "moldable plastic pellets 1 lb"
        self.assertTrue(core.matches("InstaMorph Moldable Plastic 12 oz", q))
        self.assertFalse(core.matches("Plastic Storage Bin", q))

    def test_per_pound(self):
        self.assertAlmostEqual(c.per_pound("Beads 8 oz", 10), 20)
        self.assertAlmostEqual(c.per_pound("Beads 2.5 lbs", 10), 4)
        for t in ("Beads", "Beads 8 oz 2 pack", "Resin 16 fl oz", "Beads 1/2 lb", "Beads 1 lb (16 oz)"):
            self.assertIsNone(c.per_pound(t, 10), t)

    def test_find(self):
        calls = []

        def fake(path, key, **p):
            calls.append(p)
            if p["engine"] == "google_shopping":
                return {"shopping_results": [
                    row("wood block A", 20, "Free delivery"), row("wood block B", 5, None, "tB"),
                    row("wood block C", 9, "$3 delivery"), row("wood block D", 8, None),
                    row("wood block E", 30, "Free delivery"), row("wood block F", 90, None),
                    row("Paint G", 1, "Free delivery"), dict(row("wood block H", 2, "Free"), price="$2/mo")]}
            return {"product_results": {"stores": [
                {"name": "Shop1", "link": "https://1", "price": "$5", "extracted_price": 5,
                 "shipping": "+ $9", "shipping_extracted": 9, "extracted_total": 14},
                {"name": "Shop2", "link": "https://2", "price": "$4", "extracted_price": 4, "extracted_total": 4},
                {"name": "Shop3", "price": "$1", "extracted_price": 1, "shipping": "Free",
                 "details_and_offers": ["Out of stock"]}]}}
        with mock.patch.object(c, "call", fake):
            known, unknown = c.find("wood blocks", "k")
        self.assertEqual([(o["shop"], o["total"]) for o in known], [("SC", 12), ("Shop1", 14), ("SA", 20)])
        self.assertEqual([o["shop"] for o in unknown], ["Shop2", "SD"])
        self.assertEqual(len(calls), 2)

    def test_nothing_found(self):
        with mock.patch.object(c, "call", return_value={"error": "Google hasn't returned any results"}):
            self.assertEqual(c.find("zzz", "k"), ([], []))


if __name__ == "__main__":
    unittest.main()
