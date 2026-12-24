"""Find the lowest price including shipping, using Google Shopping through SerpApi."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import core

CHECKS = 4  # products looked at more closely; each one uses a search from the monthly plan
OUNCES = {"lb": 16, "pound": 16, "oz": 1, "ounce": 1, "kg": 35.274, "kilogram": 35.274,
          "g": 0.035274, "gram": 0.035274}


class Problem(Exception):
    """Something to tell the user in plain words."""


def call(path, key, **params):
    url = f"https://serpapi.com/{path}?" + urllib.parse.urlencode(dict(params, api_key=key))
    req = urllib.request.Request(url, headers={"User-Agent": "DailyItemFinder/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            reply = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Problem("SerpApi did not accept the key. Check it and save it again.") from None
        if e.code == 429:
            raise Problem("SerpApi says you have used up your searches for now.") from None
        raise Problem(f"SerpApi had a problem (error {e.code}). Try again later.") from None
    except (OSError, ValueError):
        raise Problem("SerpApi could not be reached. Check the internet connection.") from None
    error = reply.get("error")
    if error and "any results" not in error:
        raise Problem("SerpApi said: " + str(error).replace(key, "(your key)")[:200])
    return reply


def searches_left(key):
    """Checking the account does not use up a search."""
    reply = call("account.json", key)
    return reply.get("total_searches_left", reply.get("plan_searches_left"))


def shipping_cost(text, price):
    """Turn 'Free delivery' or '$5.99 shipping' into a number. None means not known."""
    t = re.sub(r"(free\s+)?(\d+-day\s+)?returns?", "", (text or "").lower())
    if "pickup" in t or "pick up" in t or "in store" in t or "in-store" in t:
        return None
    limit = re.search(r"(?:\bon|over|above|orders?(?: of)?)\s+(?:orders?\s+)?(?:over\s+)?\$\s?(\d[\d,]*(?:\.\d+)?)", t)
    if limit:
        if "free" in t and price >= core.price_of(limit[1]):
            return 0.0
        t = t[:limit.start()]
        if "free" in t:
            return None
    if "free" in t:
        return 0.0
    amount = re.search(r"\$\s?(\d[\d,]*(?:\.\d+)?)", t)
    return core.price_of(amount[1]) if amount else None


def per_pound(title, total):
    """Price per pound when the title gives exactly one weight."""
    t = title.lower()
    if re.search(r"\bpacks?\b|\bpk\b|\bset of\b|\bfl\.? ?oz|\d\s*x\s*\d", t):
        return None
    found = re.findall(r"(?<![\d./-])(\d+(?:\.\d+)?)\s*-?\s*(lb|pound|ounce|oz|kilogram|kg|gram|g)s?\b", t)
    if len(found) != 1 or float(found[0][0]) == 0:
        return None
    return total / (float(found[0][0]) * OUNCES[found[0][1]]) * 16


def offer(title, shop, url, price, shipping):
    total = None if shipping is None else round(price + shipping, 2)
    return {"title": title, "shop": shop or "", "url": url or "", "price": price,
            "shipping": shipping, "total": total,
            "per_pound": None if total is None else per_pound(title, total)}


def usable(row):
    price = row.get("extracted_price")
    return isinstance(price, (int, float)) and price > 0 and "/mo" not in str(row.get("price"))


def stores(product, reply):
    out = []
    for s in (reply.get("product_results") or {}).get("stores") or []:
        extra = " ".join(map(str, s.get("details_and_offers") or [])).lower()
        if not usable(s) or "out of stock" in extra:
            continue
        price, ship = s["extracted_price"], s.get("shipping_extracted")
        if not isinstance(ship, (int, float)):
            ship = shipping_cost(s.get("shipping"), price)
        out.append(offer(s.get("title") or product["title"], s.get("name"), s.get("link"), price, ship))
    return out


def find(query, key, keep=lambda hit: True):
    """Return (up to 3 cheapest with known shipping, cheaper-looking ones without it)."""
    reply = call("search.json", key, engine="google_shopping", q=query, gl="us", hl="en")
    rows = []
    for r in reply.get("shopping_results") or []:
        if usable(r) and r.get("title") and core.matches(r["title"], query):
            price = r["extracted_price"]
            row = offer(r["title"], r.get("source"), r.get("product_link"), price,
                        shipping_cost(r.get("delivery"), price))
            rows.append((row, r.get("immersive_product_page_token")))
    rows.sort(key=lambda x: x[0]["total"] or x[0]["price"])
    check = [x for x in rows if x[0]["total"] is None and x[1]][:CHECKS]

    def closer(pair):
        row, token = pair
        try:
            found = stores(row, call("search.json", key, engine="google_immersive_product", page_token=token))
        except Problem:
            found = []
        return found or [row]

    offers = [row for row, token in rows if not any(row is c[0] for c in check)]
    with ThreadPoolExecutor(CHECKS) as pool:
        for found in pool.map(closer, check):
            offers += found
    unique = {}
    for o in filter(keep, offers):
        same = (o["shop"].lower(), o["title"].lower(), o["price"])
        if same not in unique or unique[same]["total"] is None:
            unique[same] = o
    known = sorted((o for o in unique.values() if o["total"] is not None), key=lambda o: o["total"])[:3]
    bar = known[2]["total"] if len(known) == 3 else float("inf")
    unknown = sorted((o for o in unique.values() if o["total"] is None and o["price"] < bar),
                     key=lambda o: o["price"])[:5]
    return known, unknown
