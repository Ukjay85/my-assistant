"""Ask the phone's rules and the computer's rules the same questions. Usage: parity.py <java classes folder> <work folder>"""
import glob, json, os, random, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
import core, cheapest, watch
random.seed(5)
Q = []
titles = ['1/8" Clear Acrylic Sheet 12 x 12', "Moldable Plastic Pellets 1 lb", "Basswood blocks 2 lbs", "Wood Dowels 1/2 in - 10 pack", "10 x10 acrylic sheet for molding",
          "2x4 lumber", "for", "", "65D resin", "5-lb bag of beads", "Caf\u00e9 table 3.5 oz", "set of 4 x 1 lb", "1.5 kg thermoplastic", "250 g pellets", "wax 1lb 2lb", "Glass class", "0 oz thing", "12\" x 12\" x 1/8\" plywood", "sheet for the shop for me", "fl oz 8 fl oz"]
for t in titles:
    Q += [["size", t], ["pound", t, 24.0]] + [[k, t, u] for u in titles for k in ("match", "words")]
for t in ["Free delivery", "$5.99 shipping", "Free on orders over $50", "$4 delivery, free over $35", "Free 30-day returns", "$6.99 delivery free 90-day returns", "Pick up today", "", "Free delivery on $25+", "+ $1,005.50", "In store", "orders over $20 $3"]:
    Q += [["ship", t, p] for p in (5.0, 30.0, 60.0)]
for h in ['<title>T &amp; x</title><meta property="og:price:amount" content="1,234.50"><meta property="og:title" content="A &quot;b&quot;">',
          '<script type="application/ld+json">{"@graph":[{"@type":["Product"],"name":"N &amp; M","offers":[{"price":"9.5","availability":"http://schema.org/OutOfStock"},{"lowPrice":4,"priceCurrency":"cad","priceSpecification":[{"priceType":"https://schema.org/ListPrice","price":"7"}]}]}]}</script>',
          '<script type="application/ld+json">{bad</script><meta name="price" content="$3"><title>Hi  there</title>',
          '<script>var a="<meta name=price content=9>"</script><p>none</p>', '<script type="application/ld+json">{"@type":"ProductGroup","name":"G","hasVariant":[{"name":"V","offers":{"price":2}}]}</script>',
          '<!-- <meta name="price" content="4"> --><meta name="price" content="0">']:
    Q.append(["html", h])
Q.append(["links", '<a href="/a?x=1&amp;y=2">One <b>two</b><img alt="pic > x"></a> <A HREF=\'b\'>B&#39;s 5 < 6</A><a>no</a><a href=c>c</a><script>"<a href=z>z</a>"</script>'])
base = datetime(2026, 12, 21, 0, 0)
for _ in range(1500):
    start, end = sorted(random.sample(range(0, 1440, 5), 2)); f = lambda m: f"{m//60:02d}:{m%60:02d}"
    now = base + timedelta(minutes=random.randrange(0, 1440 * 9), seconds=random.randrange(60)); iso = lambda d: d.isoformat()
    t = {"name": "t", "on": random.random() > .1, "every": random.choice([0, 1, 5, 7, 15, 45, 60, 240]), "start": f(start), "end": f(end),
         "days": random.sample(range(7), random.randrange(1, 8)), "date": random.choice([None, None, None, (now + timedelta(days=random.randrange(-1, 3))).date().isoformat()]),
         "done_on": random.choice([None, None, now.date().isoformat(), "2026-12-20"]), "snooze": random.choice([None, None, iso(now + timedelta(minutes=random.randrange(-9, 9)))]),
         "last": iso(now - timedelta(minutes=random.choice([0, 1, 14, 100, 5000])))}
    Q += [["due", t, iso(now)], ["next", t, iso(now)]]
LIVE = [["look", "10 x10 acrylic sheet for molding", ["www.interstateplastics.com", "www.eplastics.com"]], ["look", "moldable plastic pellets 1 lb", []], ["look", "wooden dowels", ["www.cherokeewood.com"]],
        ["price", "https://www.alumilite.com/products/amazing-casting-resin"], ["price", "https://www.homedepot.com/p/1"], ["price", "https://houstonacrylic.com/products/black-acrylic-sheet"], ["price", "https://no-such-site-zzq.com/p/1"]]
def ours(q):
    k, x, y = q[0], q[1], q[2] if len(q) > 2 else None
    if k == "size": return core.without_size(x)
    if k == "match": return core.matches(x, y)
    if k == "words": return core.has_words(x, y)
    if k == "ship": return cheapest.shipping_cost(x, y)
    if k == "pound": return cheapest.per_pound(x, y)
    if k == "html": return watch.from_html(x)
    if k == "links":
        p = core.Links(); p.feed(x); return [list(l) for l in p.found]
    if k == "due": return core.is_due(x, datetime.fromisoformat(y))
    if k == "next":
        n = core.next_time(x, datetime.fromisoformat(y)); return n and datetime.isoformat(n)
    if k == "price":
        try: return watch.read(x)
        except watch.Unreadable as e: return str(e)
    if k == "look":
        h, bad = core.look_up(core.simple_item(x, core.DEFAULTS), y)
        return {"rows": [[r["title"], r["price"], r["shop"], r["mine"]] for r in h], "failed": bad}
def java(name, qs):
    a, b = (os.path.join(sys.argv[2], name + e) for e in ("_q.json", "_a.json"))
    json.dump(qs, open(a, "w", encoding="utf-8"))
    exe = glob.glob(os.path.expanduser("~/android-tools/jdk/*/bin/java.exe"))[0]
    subprocess.run([exe, "-Dfile.encoding=UTF-8", "-cp", sys.argv[1], "my.assistant.logic.Parity", a, b], check=True)
    return json.load(open(b, encoding="utf-8"))
def norm(q, v):
    if q[0] == "next" and v: return datetime.fromisoformat(v)
    if q[0] == "look": return (sorted(json.dumps([r[0], float(r[1] or 0)] + r[2:]) for r in v["rows"]), sorted(v["failed"]))
    if isinstance(v, float): return round(v, 6)
    return v
with ThreadPoolExecutor(3) as pool:
    jobs = pool.submit(java, "rules", Q), pool.submit(java, "live", LIVE), pool.submit(lambda: [ours(q) for q in LIVE])
    theirs, live, mine = (j.result() for j in jobs)
bad = [(q, ours(q), t) for q, t in zip(Q, theirs) if norm(q, ours(q)) != norm(q, t)]
print(len(Q), "rule questions,", len(bad), "different"); [print("  ", b) for b in bad[:12]]
for q, m, t in zip(LIVE, mine, live):
    same = norm(q, m) == norm(q, t)
    print("same" if same else "DIFFERENT", q[:2], (len(m["rows"]), len(t["rows"]), m["failed"], t["failed"]) if q[0] == "look" else t)
    if not same and q[0] == "look": print("   asking the computer version again gives the same as its first answer:", norm(q, ours(q)) == norm(q, m))
    if not same: print("   computer only:", [r for r in m["rows"] if r not in t["rows"]][:4] if q[0] == "look" else m); print("   phone only:", [r for r in t["rows"] if r not in m["rows"]][:4] if q[0] == "look" else t)
