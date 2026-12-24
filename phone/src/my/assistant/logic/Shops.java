package my.assistant.logic;

import static my.assistant.logic.Json.*;

import java.io.IOException;
import java.util.*;
import java.util.concurrent.*;
import java.util.regex.*;

/** Searches shops, ordinary sites and Google Shopping. */
public final class Shops {
    private Shops() {}

    public static class Problem extends Exception { public Problem(String m) { super(m); } }

    public static class Answer {
        final Map<String, Object> item; final String site; final List<Map<String, Object>> hits; final String error;
        Answer(Map<String, Object> i, String s, List<Map<String, Object>> h, String e) { item = i; site = s; hits = h; error = e; }
    }

    /** Run jobs side by side and return the answers in order. */
    static <T> List<T> together(int most, List<Callable<T>> jobs) {
        List<T> out = new ArrayList<>();
        if (jobs.isEmpty()) return out;
        ExecutorService pool = Executors.newFixedThreadPool(Math.min(most, jobs.size()));
        try {
            for (Future<T> f : pool.invokeAll(jobs)) out.add(f.get());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException(e);
        } catch (ExecutionException e) {
            throw new IllegalStateException(e.getCause());
        } finally {
            pool.shutdownNow();
        }
        return out;
    }

    private static Map<String, Object> hit(String title, String url, Double price, boolean stock) {
        return map("title", title, "url", url, "price", price, "in_stock", stock);
    }

    private static List<Map<String, Object>> fromShop(String host, String phrase) throws IOException {
        String base = "https://" + host;
        Web.Page p = Web.fetch(base + "/search/suggest.json?q=" + Web.encode(phrase) + "&resources%5Btype%5D=product&resources%5Blimit%5D=10");
        Object found = obj(obj(obj(Json.parse(p.text)).get("resources")).get("results")).get("products");
        if (!(found instanceof List)) throw new IllegalArgumentException("not a shop search");
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object o : (List<?>) found) {
            Map<String, Object> m = obj(o);
            out.add(hit(Web.plain(str(m, "title")), Web.join(base, str(m, "url")).split("\\?")[0], Core.priceOf(m.get("price")), yes(m, "available", true)));
        }
        return out;
    }

    private static List<Map<String, Object>> fromPage(String url, List<Object> phrases) throws IOException {
        Web.Page p = Web.fetch(url);
        List<Map<String, Object>> out = new ArrayList<>();
        for (String[] l : Web.links(p.text)) {
            String link = Web.join(p.url, l[0]);
            if (link == null || !link.startsWith("http")) continue;
            for (Object w : phrases) if (Core.hasWords(l[1], w.toString())) {
                Matcher m = Pattern.compile("\\$\\s?(\\d[\\d,]*(?:\\.\\d\\d)?)").matcher(l[1]);
                out.add(hit(cut(l[1]), link, m.find() ? Core.priceOf(m.group(1)) : null, true));
                break;
            }
        }
        return out;
    }

    static String cut(String s) { return s.length() > 160 ? s.substring(0, 160) : s; }

    static Answer searchSite(Map<String, Object> item, String site) {
        List<Object> phrases = list(item, "phrases");
        String host = Core.shopOf(site);
        try {
            if (host == null) return new Answer(item, site, fromPage(Core.addressOf(site), phrases), null);
            try {
                List<Map<String, Object>> found = new ArrayList<>();
                for (Object p : phrases) found.addAll(fromShop(host, p.toString()));
                return new Answer(item, site, found, null);
            } catch (Web.Refused | RuntimeException e) {
                return new Answer(item, site, searchBox(host, phrases), null);
            }
        } catch (Exception e) {
            String why = e.getMessage();
            return new Answer(item, site, new ArrayList<>(), why == null || why.isEmpty() ? e.getClass().getSimpleName() : why);
        }
    }

    static List<Answer> searchAll(List<Map<String, Object>> items) {
        List<Callable<Answer>> jobs = new ArrayList<>();
        for (Map<String, Object> i : items) for (Object s : Json.<Object>list(i, "sites")) jobs.add(() -> searchSite(i, s.toString()));
        return together(8, jobs);
    }

    /** Lowest price first. The names of shops that could not be read are added to failed. */
    static List<Map<String, Object>> lookUp(Map<String, Object> item, List<Object> mine, List<String> failed) {
        Set<String> own = new HashSet<>();
        for (Object s : mine) own.add(Core.hostOf(s.toString()));
        Map<String, Map<String, Object>> best = new LinkedHashMap<>();
        for (Answer a : searchAll(Collections.singletonList(Core.withMine(item, mine)))) {
            String shop = Core.hostOf(a.site);
            if (a.error != null) failed.add(shop);
            for (Map<String, Object> h : a.hits)
                if (Core.wanted(item, h) && yes(h, "in_stock", true) && (num(h, "price") != null || own.contains(shop))) {
                    h.put("shop", shop);
                    h.put("mine", own.contains(shop));
                    best.put(str(h, "url"), h);
                }
        }
        List<Map<String, Object>> rows = new ArrayList<>(best.values()), out = new ArrayList<>();
        rows.sort(BY_PRICE);
        for (int n = 0; n < rows.size(); n++) if (n < 60 || yes(rows.get(n), "mine", false)) out.add(rows.get(n));
        return out;
    }

    static final Comparator<Map<String, Object>> BY_PRICE =
            Comparator.comparingDouble(h -> num(h, "price") == null ? Double.MAX_VALUE : num(h, "price"));

    // ---------- ordinary sites, through their own search box ----------

    private static final Set<String> FIELDS = new HashSet<>(Arrays.asList("q", "s", "search", "query", "keyword", "keywords",
            "search_query", "searchterm", "search_term", "w", "k"));
    private static final String[] GUESSES = {"/search?q={}", "/catalogsearch/result/?q={}", "/?s={}&post_type=product", "/search.php?search_query={}"};
    static final int MOST = 6;
    static final Map<String, List<String>> known = new ConcurrentHashMap<>();

    static boolean sameSite(String url, String host) {
        return url != null && url.matches("(?i)https?://.*") && Core.hostOf(url).split(":")[0].equals(Core.hostOf(host).split(":")[0]);
    }

    static List<String> addresses(String host) throws IOException {
        if (known.containsKey(host)) return known.get(host);
        String base = "https://" + host;
        Web.Page p = Web.fetch(base);
        List<String> out = new ArrayList<>();
        Web.read(p.text, new Web.Reader() {
            String action, field; boolean form, get; StringBuilder hidden = new StringBuilder();
            public void start(String tag, Map<String, String> a) {
                String name = a.get("name"), type = Core.low(a.containsKey("type") ? a.get("type") : "");
                if (tag.equals("form")) {
                    form = true; field = null; hidden.setLength(0);
                    action = a.containsKey("action") ? a.get("action") : "";
                    get = !"post".equalsIgnoreCase(a.get("method"));
                } else if (tag.equals("input") && form && name != null && !name.isEmpty()) {
                    if (type.equals("hidden")) hidden.append('&').append(Web.encode(name)).append('=').append(Web.encode(a.containsKey("value") ? a.get("value") : ""));
                    else if (field == null && (FIELDS.contains(Core.low(name)) || type.equals("search"))) field = name;
                }
            }
            public void text(String t) {}
            public void end(String tag) {
                if (!tag.equals("form") || !form) return;
                form = false;
                String to = Web.join(p.url, action);
                if (get && field != null && out.size() < 2 && sameSite(to, host))  // never send searches anywhere else
                    out.add(to.split("\\?")[0].replace("{", "") + "?" + Web.encode(field) + "={}" + hidden);
            }
        });
        for (String g : GUESSES) out.add(base + g);
        known.put(host, out);
        return out;
    }

    private static Map<String, String> results(String host, String phrase) throws IOException {
        Web.Refused trouble = null;
        for (String address : new ArrayList<>(addresses(host))) {
            Web.Page p;
            try {
                p = Web.fetch(address.replace("{}", Web.encode(phrase)));
            } catch (Web.Refused e) {
                trouble = e;
                if (gone(e)) {
                    List<String> left = new ArrayList<>(known.get(host));
                    left.remove(address);
                    known.put(host, left);
                }
                continue;
            }
            Map<String, String> links = new LinkedHashMap<>();
            for (String[] l : Web.links(p.text)) {
                String link = Web.join(p.url, l[0]);
                if (sameSite(link, host) && Core.matches(l[1], phrase) && !link.split("\\?")[0].equals(p.url.split("\\?")[0])
                        && !Core.low(link.split("\\?")[0].replaceFirst("^https?://[^/]*", "")).contains("search") && !links.containsKey(link))
                    links.put(link, l[1]);
            }
            if (!links.isEmpty()) {
                known.put(host, new ArrayList<>(Collections.singletonList(address)));
                return links;
            }
        }
        if (trouble != null && !gone(trouble)) throw trouble;
        return new LinkedHashMap<>();
    }

    private static boolean gone(Web.Refused e) { return e.code == 400 || e.code == 404 || e.code == 410; }

    private static List<Map<String, Object>> searchBox(String host, List<Object> phrases) throws IOException {
        Map<String, String> links = new LinkedHashMap<>();
        for (Object p : phrases) {
            int n = 0;
            for (Map.Entry<String, String> e : results(host, p.toString()).entrySet()) if (n++ < MOST) links.put(e.getKey(), e.getValue());
        }
        List<String> urls = new ArrayList<>(links.keySet());
        if (urls.size() > MOST * 2) urls = urls.subList(0, MOST * 2);
        List<Map<String, Object>> out = new ArrayList<>(), bare = new ArrayList<>();
        for (Map.Entry<String, Object> e : Watch.readAll(urls).entrySet()) {
            String label = cut(links.get(e.getKey()));
            if (e.getValue() instanceof Watch.Unreadable) { bare.add(hit(label, e.getKey(), null, true)); continue; }
            Map<String, Object> found = obj(e.getValue());
            boolean named = false;
            for (Object p : phrases) named |= Core.matches(str(found, "title"), p.toString());
            out.add(hit(named ? str(found, "title") : label, e.getKey(), num(found, "price"), yes(found, "in_stock", true)));
        }
        return !out.isEmpty() ? out : new ArrayList<>(bare.subList(0, Math.min(3, bare.size())));
    }

    /** Try a real search on a site. Returns ok, text and the address that worked. */
    static Map<String, Object> check(String host, String phrase) {
        Map<String, Object> item = map("phrases", new ArrayList<>(Collections.singletonList(phrase)));
        Answer a = searchSite(item, host);
        if (a.error != null && !a.error.startsWith("error") && !host.startsWith("www.")) {
            Answer b = searchSite(item, "www." + host);
            if (b.error == null || b.error.startsWith("error")) { a = b; host = "www." + host; }
        }
        String text;
        if (a.error != null)
            return map("ok", false, "site", host, "text", "Not added. " + host + (a.error.startsWith("error")
                    ? " blocks automatic searches (" + a.error + ")." : " could not be reached. Check the address."));
        boolean priced = false;
        for (Map<String, Object> h : a.hits) priced |= num(h, "price") != null;
        if (priced) text = host + " works. It found " + a.hits.size() + " for \"" + phrase + "\".";
        else if (!a.hits.isEmpty()) text = host + " was added. The app can find products there, but not their prices.";
        else text = host + " was added, but nothing came up for \"" + phrase + "\". It may not sell it, or may not be searchable.";
        return map("ok", true, "site", host, "text", text);
    }

    // ---------- Google Shopping, through SerpApi ----------

    private static Map<String, Object> call(String path, String key, String... params) throws Problem {
        StringBuilder url = new StringBuilder("https://serpapi.com/" + path + "?api_key=" + Web.encode(key));
        for (int n = 0; n < params.length; n += 2) url.append('&').append(params[n]).append('=').append(Web.encode(params[n + 1]));
        Map<String, Object> reply;
        try {
            reply = obj(Json.parse(Web.fetcher.get(url.toString(), 45).text));
        } catch (Web.Refused e) {
            throw new Problem(e.code == 401 ? "SerpApi did not accept the key. Check it and save it again."
                    : e.code == 429 ? "SerpApi says you have used up your searches for now."
                    : "SerpApi had a problem (error " + e.code + "). Try again later.");
        } catch (IOException | IllegalArgumentException e) {
            throw new Problem("SerpApi could not be reached. Check the internet connection.");
        }
        String error = str(reply, "error");
        if (error != null && !error.contains("any results")) throw new Problem("SerpApi said: " + cut(error.replace(key, "(your key)")));
        return reply;
    }

    static Integer searchesLeft(String key) throws Problem {
        Map<String, Object> r = call("account.json", key);
        Double n = num(r, "total_searches_left") != null ? num(r, "total_searches_left") : num(r, "plan_searches_left");
        return n == null ? null : n.intValue();
    }

    static Double shippingCost(String text, double price) {
        String t = Core.low(text == null ? "" : text).replaceAll("(free\\s+)?(\\d+-day\\s+)?returns?", "");
        if (t.contains("pickup") || t.contains("pick up") || t.contains("in store") || t.contains("in-store")) return null;
        Matcher limit = Pattern.compile("(?:\\bon|over|above|orders?(?: of)?)\\s+(?:orders?\\s+)?(?:over\\s+)?\\$\\s?(\\d[\\d,]*(?:\\.\\d+)?)").matcher(t);
        if (limit.find()) {
            if (t.contains("free") && price >= Core.priceOf(limit.group(1))) return 0.0;
            t = t.substring(0, limit.start());
            if (t.contains("free")) return null;
        }
        if (t.contains("free")) return 0.0;
        Matcher m = Pattern.compile("\\$\\s?(\\d[\\d,]*(?:\\.\\d+)?)").matcher(t);
        return m.find() ? Core.priceOf(m.group(1)) : null;
    }

    static Double perPound(String title, double total) {
        String t = Core.low(title);
        if (Pattern.compile("\\bpacks?\\b|\\bpk\\b|\\bset of\\b|\\bfl\\.? ?oz|\\d\\s*x\\s*\\d").matcher(t).find()) return null;
        Matcher m = Pattern.compile("(?<![\\d./-])(\\d+(?:\\.\\d+)?)\\s*-?\\s*(lb|pound|ounce|oz|kilogram|kg|gram|g)s?\\b").matcher(t);
        if (!m.find()) return null;
        double n = Double.parseDouble(m.group(1));
        String u = m.group(2);
        if (n == 0 || m.find()) return null;
        double ounces = u.equals("lb") || u.equals("pound") ? 16 : u.equals("oz") || u.equals("ounce") ? 1 : u.startsWith("k") ? 35.274 : 0.035274;
        return total / (n * ounces) * 16;
    }

    static Map<String, Object> offer(String title, String shop, String url, double price, Double ship) {
        Double total = ship == null ? null : Math.round((price + ship) * 100) / 100.0;
        return map("title", title, "shop", shop == null ? "" : shop, "url", url == null ? "" : url, "price", price, "shipping", ship,
                "total", total, "per_pound", total == null ? null : perPound(title, total));
    }

    private static boolean usable(Map<String, Object> r) {
        Double p = num(r, "extracted_price");
        return p != null && p > 0 && !String.valueOf(str(r, "price")).contains("/mo");
    }

    private static double cost(Map<String, Object> o) { return num(o, "total") != null ? num(o, "total") : num(o, "price"); }

    /** Fills known with up to 3 cheapest including shipping, and unknown with cheaper-looking ones without it. */
    static void find(String query, String key, Map<String, Object> item, List<Map<String, Object>> known, List<Map<String, Object>> unknown) throws Problem {
        Map<String, Object> reply = call("search.json", key, "engine", "google_shopping", "q", query, "gl", "us", "hl", "en");
        List<Map<String, Object>> rows = new ArrayList<>(), offers = new ArrayList<>();
        for (Object o : Json.<Object>list(reply, "shopping_results")) {
            Map<String, Object> r = obj(o);
            if (!usable(r) || str(r, "title") == null || !Core.matches(str(r, "title"), query)) continue;
            double p = num(r, "extracted_price");
            Map<String, Object> row = offer(str(r, "title"), str(r, "source"), str(r, "product_link"), p, shippingCost(str(r, "delivery"), p));
            row.put("token", str(r, "immersive_product_page_token"));
            rows.add(row);
        }
        rows.sort(Comparator.comparingDouble(Shops::cost));
        List<Callable<List<Map<String, Object>>>> jobs = new ArrayList<>();
        for (Map<String, Object> row : rows) {
            Object token = row.remove("token");
            if (num(row, "total") != null || token == null || jobs.size() >= 4) { offers.add(row); continue; }
            jobs.add(() -> closer(row, token.toString(), key));
        }
        for (List<Map<String, Object>> l : together(4, jobs)) offers.addAll(l);
        Map<String, Object> loose = new LinkedHashMap<>(item);
        loose.put("strict", false);
        Map<String, Map<String, Object>> unique = new LinkedHashMap<>();
        for (Map<String, Object> o : offers) {
            String same = Core.low(str(o, "shop") + "|" + str(o, "title") + "|" + num(o, "price"));
            if (Core.wanted(loose, o) && (!unique.containsKey(same) || num(unique.get(same), "total") == null)) unique.put(same, o);
        }
        List<Map<String, Object>> all = new ArrayList<>(unique.values());
        all.sort(Comparator.comparingDouble(Shops::cost));
        for (Map<String, Object> o : all) if (num(o, "total") != null && known.size() < 3) known.add(o);
        double bar = known.size() == 3 ? num(known.get(2), "total") : Double.MAX_VALUE;
        for (Map<String, Object> o : all) if (num(o, "total") == null && num(o, "price") < bar && unknown.size() < 5) unknown.add(o);
    }

    private static List<Map<String, Object>> closer(Map<String, Object> row, String token, String key) {
        List<Map<String, Object>> out = new ArrayList<>();
        try {
            Map<String, Object> r = call("search.json", key, "engine", "google_immersive_product", "page_token", token);
            for (Object o : Json.<Object>list(obj(r.get("product_results")), "stores")) {
                Map<String, Object> s = obj(o);
                if (!usable(s) || Core.low(Json.<Object>list(s, "details_and_offers").toString()).contains("out of stock")) continue;
                double p = num(s, "extracted_price");
                Double ship = num(s, "shipping_extracted");
                out.add(offer(str(s, "title") != null ? str(s, "title") : str(row, "title"), str(s, "name"), str(s, "link"), p,
                        ship != null ? ship : shippingCost(str(s, "shipping"), p)));
            }
        } catch (Problem e) {
            out.clear();
        }
        return out.isEmpty() ? new ArrayList<>(Collections.singletonList(row)) : out;
    }
}
