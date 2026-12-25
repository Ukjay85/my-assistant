"""Reminder rules, saved data and the daily item search. No window code in here."""
import copy
import html
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from html.parser import HTMLParser

import messages

# Shops that any new search also checks, besides the ones in the starting searches
MORE_SHOPS = ["houstonacrylic.com", "www.delviesplastics.com", "www.inventables.com",
              "makerstock.com", "www.falkendesign.com"]
KEEP = 8  # past searches to remember, besides the daily ones
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

DEFAULTS = {
    "tasks": [],
    "items": [
        {
            "name": "Plastic for molding",
            "phrases": ["moldable plastic", "thermoplastic", "casting resin"],
            "skip": ["wax", "rubber", "silicone", "plaster", "armature", "glove", "mask", "how to use"],
            "max_price": None,
            "sites": ["www.cosplaysupplies.com", "www.alumilite.com",
                      "www.sculpturesupply.com", "www.brickintheyard.com"],
        },
        {
            "name": "Wood pieces",
            "phrases": ["wood blocks", "wood shapes", "basswood"],
            "skip": ["rasp", "plugs", "knife", "drawknife", "spokeshave"],
            "max_price": None,
            "sites": ["woodpeckerscrafts.com", "www.craftparts.com",
                      "www.bearwood.com", "www.woodcraft.com"],
        },
    ],
    "search_time": "09:00",
    "last_search": "",
    "finds": {},
    "watches": [],
    "my_sites": [],
    "messages": messages.STARTERS,
    "shops_added": 1,
    "mail_accounts": [],
    "business_facts": "",
    "serpapi_key": "",
    "sound": True,
    "sound_file": "",
}


# ---------- saved data ----------

def load(path):
    """Return (data, warning). A damaged file is set aside, never overwritten."""
    data = copy.deepcopy(DEFAULTS)
    if not os.path.exists(path):
        return data, None
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        if not isinstance(saved, dict):
            raise ValueError("unexpected contents")
        saved.setdefault("shops_added", 0)  # files from before this was tracked
        data.update(saved)
        refresh_searches(data)
        return data, None
    except ValueError:
        aside = path + datetime.now().strftime(".damaged-%Y%m%d-%H%M%S")
        os.replace(path, aside)
        return data, "The saved file could not be read. It was kept as:\n" + aside


def refresh_searches(data):
    """Once: give searches made from just a name the newer shops and simpler search words."""
    if data["shops_added"] < 1:
        for item in data["items"]:
            if item.get("strict"):
                item["sites"] += [s for s in MORE_SHOPS if s not in item["sites"]]
                if item["phrases"] == [item["name"]]:
                    item["phrases"] = [without_size(item["name"])]
        data["shops_added"] = 1


def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


# ---------- reminders ----------

def parse_time(text):
    """Accept 9:00, 09:00, 9am, 2:30 pm. Return HH:MM."""
    t = text.strip().lower().replace(" ", "").replace(".", "")
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)?", t)
    if m:
        h, mins, half = int(m[1]), int(m[2] or 0), m[3]
        if half and 1 <= h <= 12:
            h = h % 12 + (12 if half == "pm" else 0)
        elif half:
            h = 99
        if h < 24 and mins < 60:
            return f"{h:02d}:{mins:02d}"
    raise ValueError(f'"{text}" is not a time. Try 9:00 am or 14:30.')


def show_time(hhmm):
    return datetime.strptime(hhmm, "%H:%M").strftime("%I:%M %p").lstrip("0")


def at(day, hhmm):
    return datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())


def runs_on(task, day):
    if task.get("date"):
        return task["date"] == day.isoformat()
    return day.weekday() in task["days"]


def latest_slot(task, now):
    """The most recent moment today this task was meant to remind, or None."""
    if not runs_on(task, now.date()):
        return None
    start = at(now.date(), task["start"])
    if now < start:
        return None
    if not task["every"]:
        return start
    upto = min(now, at(now.date(), task["end"]))
    step = timedelta(minutes=task["every"])
    return start + step * ((upto - start) // step)


def is_due(task, now):
    if not task["on"] or task.get("done_on") == now.date().isoformat():
        return False
    if task.get("snooze"):
        return now >= datetime.fromisoformat(task["snooze"])
    slot = latest_slot(task, now)
    return bool(slot) and slot > datetime.fromisoformat(task["last"])


def mark_reminded(task, now):
    task["last"] = now.isoformat()
    task["snooze"] = None


def next_time(task, now):
    """When this task will next remind, or None."""
    if not task["on"]:
        return None
    done_today = task.get("done_on") == now.date().isoformat()
    if task.get("snooze") and not done_today:
        return max(now, datetime.fromisoformat(task["snooze"]))
    if task.get("date"):
        days = [datetime.fromisoformat(task["date"]).date()]
    else:
        days = [now.date() + timedelta(days=n) for n in range(8)]
    for day in days:
        if day < now.date() or not runs_on(task, day):
            continue
        if day == now.date() and done_today:
            continue
        slot = at(day, task["start"])
        end = at(day, task["end"]) if task["every"] else slot
        if slot <= now and task["every"]:
            step = timedelta(minutes=task["every"])
            slot += step * ((now - slot) // step + 1)
        if now < slot <= end:
            return slot
    return None


# ---------- daily search ----------

def search_due(data, now):
    return (data["last_search"] != now.date().isoformat()
            and now >= at(now.date(), data["search_time"]))


def fetch(url, limit=4_000_000):
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("not a web address")
    req = urllib.request.Request(url, headers={"User-Agent": "DailyItemFinder/1.0"})
    with urllib.request.urlopen(req, timeout=12) as r:
        charset = r.headers.get_content_charset() or "utf-8"
        return r.read(limit).decode(charset, "replace"), r.url


def price_of(value):
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


class Links(HTMLParser):
    """Collect every link on a page with its text."""

    def __init__(self):
        super().__init__()
        self.found, self.href, self.text = [], None, []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.href, self.text = attrs["href"], []
        elif tag == "img" and self.href and attrs.get("alt"):
            self.text.append(attrs["alt"])

    def handle_data(self, text):
        if self.href:
            self.text.append(text)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.found.append((self.href, " ".join(" ".join(self.text).split())))
            self.href = None


def has_words(text, phrase):
    """True when every word is in the text. A trailing 's' does not matter."""
    text = text.lower()
    words = re.findall(r"\w+", phrase.lower())
    return bool(words) and all(
        re.search(r"\b" + re.escape(w[:-1] if len(w) > 3 and w.endswith("s") else w), text)
        for w in words)


SIZE = r"(?:lbs?|pounds?|oz|ounces?|kgs?|kilograms?|g|grams?|inch(?:es)?|in|ft|mm|cm|pack|count|ct|pcs)"


def without_size(query):
    """'10 x 10 acrylic sheet for molding' becomes 'acrylic sheet'.

    Few shops can search by size, or by what something is for."""
    one = r"\d[\d./]*\s*-?\s*(?:\"|'|" + SIZE + r"\b)?"  # such as 12, 1/8" or 10 inch
    plain = re.sub(r"(?<!\w)" + one + r"(?:\s*x\s*" + one + r")+", " ", query, flags=re.I)
    plain = re.sub(r"\b\d[\d./]*\s*-?\s*(?:" + SIZE + r"\b|\"|')", " ", plain, flags=re.I)
    plain = " ".join(plain.split())
    return re.split(r"\s+for\s+", plain, flags=re.I)[0].strip() or plain or query


def matches(title, query):
    """Most of the words asked for must be in the title. Sizes are not required."""
    words = [w for w in re.findall(r"[a-z0-9]+", without_size(query).lower())
             if w not in ("for", "the", "and", "a", "of", "with")]
    return not words or sum(has_words(title, w) for w in words) >= 0.6 * len(words)


def simple_item(name, data):
    """An item made from just a name: search for it in every shop we know."""
    sites = [s for i in DEFAULTS["items"] + data["items"] for s in i["sites"] if split_site(s)[0]] + MORE_SHOPS
    return {"name": name, "phrases": [without_size(name)], "skip": [], "max_price": None,
            "sites": list(dict.fromkeys(sites)), "strict": True}


def add_search(data, name):
    """Remember a search so it can be run again. The oldest ones that are not daily drop off."""
    for item in data["items"]:
        if item["name"].lower() == name.lower():
            return item
    item = dict(simple_item(name, data), daily=False)
    data["items"].insert(0, item)
    for old in [i for i in data["items"] if not i.get("daily", True)][KEEP:]:
        data["items"].remove(old)
    return item


def look_up(item, mine=()):
    """Run one search in its shops. Return (results with the lowest price first, shops that failed).

    Results from the person's own sites are marked, and stay in even when no price could be read."""
    best, failed, own = {}, [], {host_of(s) for s in mine}
    for _, site, hits, error in search_all([with_mine(item, mine)]):
        shop = host_of(site)
        if error:
            failed.append(shop)
        for h in hits:
            if wanted(item, h) and h["in_stock"] and (h["price"] is not None or shop in own):
                best[h["url"]] = dict(h, shop=shop, mine=shop in own)
    rows = sorted(best.values(), key=lambda h: (h["price"] is None, h["price"] or 0))
    return rows[:60] + [h for h in rows[60:] if h["mine"]], failed


def compare(item, rows, today):
    """Say what changed since this search was last run on an earlier day, and remember today's prices.

    Return a note for each row and the day compared with (None the first time)."""
    if item.get("last_on") != today:
        item["before"], item["before_on"] = item.get("last"), item.get("last_on")
    prices = {r["shop"] + "|" + r["title"]: r["price"] for r in rows if r["price"] is not None}
    before = item.get("before") or {}
    if not before.keys() & prices.keys():  # first time, or a different kind of search
        before = None
    notes = []
    for key, price in prices.items():
        old = before.get(key) if before is not None else price
        notes.append("New" if old is None else f"Cheaper, was ${old:,.2f}" if price < old
                     else f"Went up, was ${old:,.2f}" if price > old else "")
    by_key = dict(zip(prices, notes))
    if prices:
        item["last"], item["last_on"] = prices, today
    return [by_key.get(r["shop"] + "|" + r["title"], "") for r in rows], item.get("before_on") if before is not None else None


def from_shop(site, phrase):
    """Ask a shop's own product search. Works for shops that run on Shopify."""
    base = "https://" + site
    query = urllib.parse.urlencode({
        "q": phrase, "resources[type]": "product", "resources[limit]": 10})
    text, _ = fetch(f"{base}/search/suggest.json?{query}")
    out = []
    for p in json.loads(text)["resources"]["results"]["products"]:
        link = urllib.parse.urljoin(base, p["url"]).split("?")[0]
        out.append({"title": html.unescape(p["title"]), "url": link,
                    "price": price_of(p.get("price")),
                    "in_stock": bool(p.get("available", True))})
    return out


def from_page(url, phrases):
    """Read one page and keep the links that mention what we want."""
    text, final = fetch(url)
    parser = Links()
    parser.feed(text)
    out = []
    for href, label in parser.found:
        try:
            link = urllib.parse.urljoin(final, href).split("#")[0]
        except ValueError:
            continue
        if link.startswith(("http://", "https://")) and any(has_words(label, p) for p in phrases):
            m = re.search(r"\$\s?(\d[\d,]*(?:\.\d\d)?)", label)
            out.append({"title": label[:160], "url": link,
                        "price": price_of(m[1]) if m else None, "in_stock": True})
    return out


def split_site(text):
    """Return (shop host or None, full address)."""
    text = text.strip()
    url = text if "://" in text else "https://" + text
    parts = urllib.parse.urlsplit(url)
    whole_shop = parts.path in ("", "/") and not parts.query
    return (parts.netloc if whole_shop else None), url


def search_site(item, site):
    """Return (item, site, results, error)."""
    host, url = split_site(site)
    try:
        if host:
            try:
                found = []
                for phrase in item["phrases"]:
                    found += from_shop(host, phrase)
                return item, site, found, None
            except (urllib.error.HTTPError, ValueError, KeyError, TypeError):
                import sites  # not at the top, because sites uses this file too
                return item, site, sites.search(host, item["phrases"]), None
        return item, site, from_page(url, item["phrases"]), None
    except Exception as e:  # one bad site must not stop the others
        reason = f"error {e.code}" if isinstance(e, urllib.error.HTTPError) else str(e)
        return item, site, [], reason or type(e).__name__


def host_of(site):
    return split_site(site)[1].split("/")[2].lower().removeprefix("www.")


def with_mine(item, mine):
    """The item with the person's own sites added to its shops."""
    have = {host_of(s) for s in item["sites"]}
    return dict(item, sites=item["sites"] + [s for s in mine if host_of(s) not in have])


def search_all(items):
    jobs = [(i, s) for i in items if i["phrases"] for s in i["sites"]]
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(lambda j: search_site(*j), jobs))


def wanted(item, hit):
    if any(has_words(hit["title"], w) for w in item["skip"]):
        return False
    if item.get("strict") and not any(matches(hit["title"], p) for p in item["phrases"]):
        return False
    if hit["price"] == 0:  # shops list free videos and guides as products
        return False
    limit = item["max_price"]
    return limit is None or hit["price"] is None or hit["price"] <= limit


def merge(data, results, today):
    """Add results to the saved finds. Return (new count, cheaper count)."""
    new, cheaper = set(), set()
    for item, site, hits, _ in results:
        for hit in hits:
            if not wanted(item, hit):
                continue
            key = item["name"] + "|" + hit["url"]
            old = data["finds"].get(key)
            entry = dict(hit, item=item["name"], site=split_site(site)[1].split("/")[2],
                         first=old["first"] if old else today, last=today,
                         was=old.get("was") if old else None,
                         changed=old.get("changed") if old else None)
            if not old:
                new.add(key)
            elif None not in (old["price"], hit["price"]) and old["price"] != hit["price"]:
                entry["was"], entry["changed"] = old["price"], today
                if hit["price"] < old["price"]:
                    cheaper.add(key)
            data["finds"][key] = entry
    return len(new), len(cheaper)
