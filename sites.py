"""Search an ordinary website through its own search box, and read prices from what it finds."""
import urllib.error
import urllib.parse
from html.parser import HTMLParser

import core
import watch

FIELDS = ("q", "s", "search", "query", "keyword", "keywords", "search_query", "searchterm", "search_term", "w", "k")
GUESSES = ("/search?q={}", "/catalogsearch/result/?q={}", "/?s={}&post_type=product", "/search.php?search_query={}")
MOST = 6  # product pages opened for one search, to be gentle on the site
known = {}  # site -> search addresses that may work, kept while the app is open


class Forms(HTMLParser):
    """Find a page's search box: where it sends the words, and under what name."""

    def __init__(self):
        super().__init__()
        self.form, self.boxes = None, []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self.form = {"action": a.get("action", ""), "get": a.get("method", "get").lower() != "post",
                         "hidden": [], "field": None}
        elif tag == "input" and self.form and a.get("name"):
            if a.get("type", "").lower() == "hidden":
                self.form["hidden"].append((a["name"], a.get("value", "")))
            elif a["name"].lower() in FIELDS or a.get("type", "").lower() == "search":
                self.form["field"] = self.form["field"] or a["name"]

    def handle_endtag(self, tag):
        if tag == "form" and self.form:
            if self.form["get"] and self.form["field"]:
                self.boxes.append(self.form)
            self.form = None


def search_addresses(host):
    """Addresses to try, with {} where the words go. The site's own search box comes first."""
    if host in known:
        return known[host]
    base = "https://" + host
    text, final = core.fetch(base)
    parser = Forms()
    parser.feed(text)
    out = []
    for box in parser.boxes[:2]:
        extra = urllib.parse.urlencode(box["hidden"]).replace("{", "").replace("}", "")
        action = urllib.parse.urljoin(final, box["action"]).split("#")[0].split("?")[0].replace("{", "")
        if same_site(action, host):  # never send searches anywhere else
            out.append(f"{action}?{box['field']}={{}}" + ("&" + extra if extra else ""))
    known[host] = out + [base + g for g in GUESSES]
    return known[host]


def same_site(url, host):
    def bare(name):
        return name.lower().split(":")[0].removeprefix("www.")
    parts = urllib.parse.urlsplit(url)
    return parts.scheme in ("http", "https") and bare(parts.netloc) == bare(host)


def results(host, phrase):
    """Product links on the site's search page that match the words."""
    trouble = None
    for address in list(search_addresses(host)):
        url = address.format(urllib.parse.quote_plus(phrase))
        try:
            text, final = core.fetch(url)
        except urllib.error.HTTPError as e:
            trouble = e
            if e.code in (400, 404, 410):  # no such page, so do not ask again
                known[host] = [a for a in known[host] if a != address]
            continue
        parser = core.Links()
        parser.feed(text)
        links = {}
        for href, label in parser.found:
            try:
                link = urllib.parse.urljoin(final, href).split("#")[0]
            except ValueError:
                continue
            if (same_site(link, host) and core.matches(label, phrase) and link.split("?")[0] != final.split("?")[0]
                    and "search" not in urllib.parse.urlsplit(link).path.lower()):
                links.setdefault(link, label)
        if links:
            known[host] = [address]
            return links
    if trouble and trouble.code not in (400, 404, 410):
        raise trouble
    return {}


def search(host, phrases):
    """Return finds like the ones a shop search gives, with prices read from the product pages.

    Without any readable price, return a few links with no price, so they can still be opened."""
    links = {}
    for phrase in phrases:
        links.update(list(results(host, phrase).items())[:MOST])
    out, bare = [], []
    for url, answer in watch.read_all(list(links)[:MOST * 2]).items():
        if isinstance(answer, dict):
            title = answer["title"] if any(core.matches(answer["title"], p) for p in phrases) else links[url][:160]
            out.append({"title": title, "url": url, "price": answer["price"], "in_stock": answer["in_stock"]})
        else:
            bare.append({"title": links[url][:160], "url": url, "price": None, "in_stock": True})
    return out or bare[:3]


def check(host, phrase):
    """Try a real search. Return (can it be added, what to tell the person, the address that worked)."""
    item = {"phrases": [phrase]}
    _, _, hits, error = core.search_site(item, host)
    if error and not error.startswith("error") and not host.startswith("www."):
        again = core.search_site(item, "www." + host)  # some sites only answer with www in front
        if not again[3] or again[3].startswith("error"):
            host, hits, error = "www." + host, again[2], again[3]
    if error:
        if error.startswith("error"):
            return False, f"Not added. {host} blocks automatic searches ({error}).", host
        return False, f"Not added. {host} could not be reached. Check the address.", host
    if any(h["price"] is not None for h in hits):
        return True, f'{host} works. It found {len(hits)} for "{phrase}".', host
    if hits:
        return True, f"{host} was added. The app can find products there, but not their prices.", host
    return True, f'{host} was added, but nothing came up for "{phrase}". It may not sell it, or may not be searchable.', host
