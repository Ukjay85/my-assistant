import copy
import json
import os
import tempfile
import unittest
import urllib.parse

import core
import messages

ABOUT = {"product": 'Acrylic 1/8" & "clear"', "price": "$5.00", "shop": "x.com", "link": "https://x.com/p?a=1&b=2"}


class Messages(unittest.TestCase):
    def test_details_are_filled_in(self):
        self.assertEqual(messages.fill("{product} {price} {link} {odd}", ABOUT),
                         'Acrylic 1/8" & "clear" $5.00 https://x.com/p?a=1&b=2 {odd}')
        self.assertEqual(messages.fill("{product}, {price}", None), "[product], [price]")
        self.assertEqual(messages.fill("{price}", dict(ABOUT, price="")), "[price]")

    def test_claude_link_keeps_every_character(self):
        text = messages.request("caf\u00e9 100% & #1 + it's\nline 2?", ABOUT)
        link = messages.claude_link(text)
        self.assertTrue(link.startswith("claude://claude.ai/new?q="))
        self.assertNotIn(" ", link)
        self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(link).query), {"q": [text]})

    def test_email_link(self):
        parts = urllib.parse.parse_qs(urllib.parse.urlsplit(messages.email_link("A & B", "one\ntwo")).query)
        self.assertEqual(parts, {"subject": ["A & B"], "body": ["one\r\ntwo"]})

    def test_too_long_for_a_link(self):
        self.assertIsNone(messages.claude_link("x" * 3000))
        self.assertIsNone(messages.email_link("", "x" * 3000))

    def test_starters_reach_older_files_but_stay_removed(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            for saved, want in (({"tasks": []}, messages.STARTERS), ({"messages": []}, [])):
                with open(p, "w") as f:
                    json.dump(saved, f)
                self.assertEqual(core.load(p)[0]["messages"], want)
        data = copy.deepcopy(core.DEFAULTS)
        data["messages"][0]["name"] = "changed"
        self.assertNotEqual(messages.STARTERS[0]["name"], "changed")


if __name__ == "__main__":
    unittest.main()
