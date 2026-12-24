"""Watch single product pages: read the price, and decide when a discount is worth a popup."""
import html
import json
import re
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

import core


class Unreadable(Exception):
    """Why a page's price could not be read, in plain words. offline is True for connection trouble."""

    def __init__(self, text, offline=False):
        super().__init__(text)
        self.offline = offline


def clean_url(text):
    text = text.strip()
    url = text if "://" in text else "https://" + text
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or "." not in parts.netloc or re.search(r"\s", text):
        raise ValueError("Paste the full link to the product's page.")
    if parts.path in ("", "/") and not parts.query:
        raise ValueError("That is a shop's front page. Open the product and copy that link instead.")
    return urllib.parse.urlunsplit(parts._replace(fragment=""))


def amount(value):
    price = core.price_of(re.sub(r"[^\d.,]", "", str(value))) if value is not None else None
    return price if price and 0 < price < 10_000_000 else None


def product(title, price, was=None, in_stock=True, currency="USD"):
    title = " ".join(html.unescape(str(title or "")).split())[:160] or "Product"
    return {"title": title, "price": price, "was": was if was and was > price else None,
            "in_stock": in_stock, "currency": str(currency or "USD").upper()[:3]}


def from_shopify(url):
    """Many smaller shops give a tidy copy of each product. None means this is not one of them."""
    parts = urllib.parse.urlsplit(url)
    m = re.search(r"/products/([^/]+?)(?:\.js)?/?$", parts.path)
    if not m:
        return None
    try:
        data = json.loads(core.fetch(f"{parts.scheme}://{parts.netloc}/products/{m[1]}.js")[0])
        wanted = urllib.parse.parse_qs(parts.query).get("variant", [""])[0]
        sizes = data["variants"]
        # Without a chosen size, always follow the cheapest one so prices compare fairly.
        size = next((v for v in sizes if str(v["id"]) == wanted), None) or min(sizes, key=lambda v: v["price"])
        title = data["title"] + (f" ({size['title']})" if len(sizes) > 1 else "")
        if not size["price"]:
            return None
        return product(title, size["price"] / 100, (size.get("compare_at_price") or 0) / 100,
                       bool(size.get("available", True)))
    except (urllib.error.HTTPError, ValueError, KeyError, TypeError):
        return None


class Page(HTMLParser):
    """Collect the price details shops put in a page for search engines."""

    def __init__(self):
        super().__init__()
        self.blocks, self.meta, self.title, self.inside = [], {}, "", None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        self.inside = None
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self.inside = "data"
            self.blocks.append("")
        elif tag == "title" and not self.title:
            self.inside = "title"
        name = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
        if name and "content" in a:
            self.meta.setdefault(name, a["content"])

    def handle_data(self, text):
        if self.inside == "data":
            self.blocks[-1] += text
        elif self.inside == "title":
            self.title += text

    def handle_endtag(self, tag):
        self.inside = None


def walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


def as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def from_offers(item):
    best = None
    for o in as_list(item.get("offers")):
        if not isinstance(o, dict):
            continue
        price, was = amount(o.get("price")) or amount(o.get("lowPrice")), None
        for spec in as_list(o.get("priceSpecification")):
            if isinstance(spec, dict):
                kind = str(spec.get("priceType", ""))
                if "Strikethrough" in kind or "ListPrice" in kind:
                    was = amount(spec.get("price"))
                elif not price:
                    price = amount(spec.get("price"))
        if price and (best is None or price < best["price"]):
            stock = str(o.get("availability", ""))
            best = product(item.get("name"), price, was, not re.search(r"OutOfStock|SoldOut|Discontinued", stock),
                           o.get("priceCurrency"))
    return best


def from_html(text):
    page = Page()
    page.feed(text)
    for block in page.blocks:
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for node in walk(data):
            if any(str(t).split("/")[-1] in ("Product", "ProductGroup") for t in as_list(node.get("@type"))):
                variants = [v for v in as_list(node.get("hasVariant")) if isinstance(v, dict)]
                for found in [from_offers(node)] + [from_offers(v) for v in variants]:
                    if found:
                        return found
    m = page.meta
    price = amount(m.get("product:sale_price:amount") or m.get("product:price:amount")
                   or m.get("og:price:amount") or m.get("price"))
    if price:
        stock = (m.get("product:availability") or m.get("og:availability") or m.get("availability") or "").lower()
        return product(m.get("og:title") or page.title, price, amount(m.get("product:original_price:amount")),
                       not re.search(r"out ?of ?stock|oos|soldout", stock),
                       m.get("product:price:currency") or m.get("og:price:currency") or m.get("pricecurrency"))
    return None


def read(url):
    """Return the product on this page, or raise Unreadable."""
    try:
        found = from_shopify(url) or from_html(core.fetch(url)[0])
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise Unreadable("That page no longer exists.") from None
        raise Unreadable(f"This shop blocks automatic checks (error {e.code}).") from None
    except (OSError, ValueError) as e:
        raise Unreadable("The page could not be reached.", offline=isinstance(e, OSError)) from None
    if not found:
        raise Unreadable("The app could not find a price on that page. The shop may hide it or block automatic checks.")
    return found


def read_all(urls):
    """Return {url: product or Unreadable}."""
    def one(url):
        try:
            return url, read(url)
        except Unreadable as e:
            return url, e
        except Exception as e:  # one odd page must not stop the others
            return url, Unreadable(f"The page could not be understood ({type(e).__name__}).")
    with ThreadPoolExecutor(6) as pool:
        return dict(pool.map(one, urls))


def reasons(w):
    """Why the price now is a good one. Empty when it is not."""
    out = []
    if w["target"] and w["price"] <= w["target"]:
        out.append("target")
    if w["price"] < w["usual"]:
        out.append("dropped")
    if w["was"]:
        out.append("sale")
    return out


def start(url, found, target, today):
    """Begin watching. The price now is already on screen, so it needs no popup."""
    w = dict(found, url=url, target=target, usual=found["price"], checked=today, error="", fails=0, told=None)
    if reasons(w) and w["in_stock"]:
        w["told"] = w["price"]
    return w


def update(w, answer, today):
    """Save a new check. Return 'deal' or 'trouble' when it deserves a popup, else None."""
    if isinstance(answer, Unreadable):
        w["error"] = str(answer)
        if today != w.get("failed_on"):
            w["fails"], w["failed_on"] = w["fails"] + 1, today
            return "trouble" if w["fails"] == 3 else None
        return None
    if answer["currency"] != w["currency"]:  # not comparable, so start afresh
        w.update(usual=answer["price"], told=None)
    w.update(answer, checked=today, error="", fails=0, failed_on=None)
    w["usual"] = max(w["usual"], w["price"])
    if not reasons(w):
        w["told"] = None
        return None
    if w["in_stock"] and (w["told"] is None or w["price"] < w["told"]):
        w["told"] = w["price"]
        return "deal"
    return None
