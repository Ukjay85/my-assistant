package my.assistant.logic;

import static my.assistant.logic.Json.*;

import java.io.IOException;
import java.util.*;
import java.util.concurrent.Callable;
import java.util.regex.*;

/** Reads the price on a product's page, and decides when a discount is worth an alert. */
public final class Watch {
    private Watch() {}

    public static class Unreadable extends Exception {
        final boolean offline;
        Unreadable(String text, boolean offline) { super(text); this.offline = offline; }
    }

    static String cleanUrl(String text) throws Shops.Problem {
        String t = text.trim(), url = Core.addressOf(t).split("#")[0];
        if (!url.matches("(?i)https?://[^/?\\s]+\\.[^\\s]+")) throw new Shops.Problem("Paste the full link to the product's page.");
        if (Core.shopOf(url) != null) throw new Shops.Problem("That is a shop's front page. Open the product and copy that link instead.");
        return url;
    }

    static Double amount(Object v) {
        if (v == null) return null;
        Double p = v instanceof Number ? (Double) ((Number) v).doubleValue() : Core.priceOf(v.toString().replaceAll("[^\\d.,]", ""));
        return p != null && p > 0 && p < 10_000_000 ? p : null;
    }

    static Map<String, Object> product(String title, double price, Double was, boolean stock, String currency) {
        String t = Shops.cut(Web.tidy(Web.plain(title == null ? "" : title)));
        String c = currency == null || currency.isEmpty() ? "USD" : currency.toUpperCase(Locale.ROOT);
        return map("title", t.isEmpty() ? "Product" : t, "price", price, "was", was != null && was > price ? was : null, "in_stock", stock,
                "currency", c.length() > 3 ? c.substring(0, 3) : c);
    }

    private static Map<String, Object> fromShopify(String url) throws IOException {
        Matcher m = Pattern.compile("^(https?://[^/]+)[^?]*/products/([^/?]+?)(?:\\.js)?/?(?:\\?(.*))?$").matcher(url);
        if (!m.find()) return null;
        try {
            Map<String, Object> d = obj(Json.parse(Web.fetch(m.group(1) + "/products/" + m.group(2) + ".js").text)), size = null;
            Matcher v = Pattern.compile("(?:^|&)variant=(\\d+)").matcher(m.group(3) == null ? "" : m.group(3));
            String want = v.find() ? v.group(1) : "";
            List<Object> sizes = list(d, "variants");
            for (Object o : sizes) if (!want.isEmpty() && Json.write(obj(o).get("id")).equals(want)) size = obj(o);
            if (size == null) for (Object o : sizes) if (size == null || num(obj(o), "price") < num(size, "price")) size = obj(o);
            if (size == null || num(size, "price") == null || num(size, "price") == 0) return null;
            Double was = num(size, "compare_at_price");
            return product(str(d, "title") + (sizes.size() > 1 ? " (" + str(size, "title") + ")" : ""), num(size, "price") / 100,
                    was == null ? null : was / 100, yes(size, "available", true), null);
        } catch (Web.Refused | RuntimeException e) {
            return null;
        }
    }

    private static void walk(Object node, List<Map<String, Object>> out) {
        if (node instanceof Map) { out.add(obj(node)); for (Object v : ((Map<?, ?>) node).values()) walk(v, out); }
        else if (node instanceof List) for (Object v : (List<?>) node) walk(v, out);
    }

    private static List<?> asList(Object v) { return v instanceof List ? (List<?>) v : v == null ? Collections.emptyList() : Collections.singletonList(v); }

    private static Map<String, Object> fromOffers(Map<String, Object> item) {
        Map<String, Object> best = null;
        for (Object x : asList(item.get("offers"))) {
            Map<String, Object> o = obj(x);
            Double price = amount(o.get("price")), was = null;
            if (price == null) price = amount(o.get("lowPrice"));
            for (Object y : asList(o.get("priceSpecification"))) {
                Map<String, Object> s = obj(y);
                String kind = String.valueOf(s.get("priceType"));
                if (kind.contains("Strikethrough") || kind.contains("ListPrice")) was = amount(s.get("price"));
                else if (price == null) price = amount(s.get("price"));
            }
            if (price != null && (best == null || price < num(best, "price")))
                best = product(str(item, "name"), price, was, !String.valueOf(o.get("availability")).matches("(?s).*(OutOfStock|SoldOut|Discontinued).*"), str(o, "priceCurrency"));
        }
        return best;
    }

    static Map<String, Object> fromHtml(String text) {
        List<String> blocks = new ArrayList<>();
        Map<String, String> meta = new HashMap<>();
        StringBuilder title = new StringBuilder();
        Web.read(text, new Web.Reader() {
            int inside;
            public void start(String tag, Map<String, String> a) {
                inside = 0;
                if (tag.equals("script") && a.containsKey("type") && Core.low(a.get("type")).contains("ld+json")) inside = 1;
                else if (tag.equals("title") && title.length() == 0) inside = 2;
                for (String k : new String[]{"property", "name", "itemprop"}) if (a.get(k) != null && !a.get(k).isEmpty()) {
                    if (a.containsKey("content") && !meta.containsKey(Core.low(a.get(k)))) meta.put(Core.low(a.get(k)), a.get("content"));
                    break;
                }
            }
            public void text(String t) { if (inside == 1) blocks.add(t); else if (inside == 2) title.append(t); }
            public void end(String tag) { inside = 0; }
        });
        for (String b : blocks) {
            List<Map<String, Object>> nodes = new ArrayList<>();
            try { walk(Json.parse(b), nodes); } catch (IllegalArgumentException e) { continue; }
            for (Map<String, Object> n : nodes) for (Object type : asList(n.get("@type"))) {
                String t = String.valueOf(type).replaceFirst(".*/", "");
                if (!t.equals("Product") && !t.equals("ProductGroup")) continue;
                Map<String, Object> found = fromOffers(n);
                if (found != null) return found;
                for (Object v : asList(n.get("hasVariant"))) if ((found = fromOffers(obj(v))) != null) return found;
            }
        }
        Double price = amount(first(meta, "product:sale_price:amount", "product:price:amount", "og:price:amount", "price"));
        if (price == null) return null;
        String stock = first(meta, "product:availability", "og:availability", "availability");
        String name = first(meta, "og:title");
        return product(name != null ? name : title.toString(), price, amount(meta.get("product:original_price:amount")),
                stock == null || !Pattern.compile("out ?of ?stock|oos|soldout").matcher(Core.low(stock)).find(),
                first(meta, "product:price:currency", "og:price:currency", "pricecurrency"));
    }

    private static String first(Map<String, String> m, String... keys) {
        for (String k : keys) if (m.get(k) != null && !m.get(k).isEmpty()) return m.get(k);
        return null;
    }

    static Map<String, Object> read(String url) throws Unreadable {
        Map<String, Object> found;
        try {
            found = fromShopify(url);
            if (found == null) found = fromHtml(Web.fetch(url).text);
        } catch (Web.Refused e) {
            throw new Unreadable(e.code == 404 || e.code == 410 ? "That page no longer exists."
                    : "This shop blocks automatic checks (error " + e.code + ").", false);
        } catch (IOException e) {
            throw new Unreadable("The page could not be reached.", true);
        } catch (RuntimeException e) {
            throw new Unreadable("The page could not be understood.", false);
        }
        if (found == null) throw new Unreadable("The app could not find a price on that page. The shop may hide it or block automatic checks.", false);
        return found;
    }

    /** {address: product details, or Unreadable} */
    static Map<String, Object> readAll(List<String> urls) {
        List<Callable<Object>> jobs = new ArrayList<>();
        for (String u : urls) jobs.add(() -> { try { return read(u); } catch (Unreadable e) { return e; } });
        List<Object> answers = Shops.together(6, jobs);
        Map<String, Object> out = new LinkedHashMap<>();
        for (int n = 0; n < urls.size(); n++) out.put(urls.get(n), answers.get(n));
        return out;
    }

    static List<String> reasons(Map<String, Object> w) {
        List<String> out = new ArrayList<>();
        double p = num(w, "price");
        if (num(w, "target") != null && p <= num(w, "target")) out.add("target");
        if (p < num(w, "usual")) out.add("dropped");
        if (num(w, "was") != null) out.add("sale");
        return out;
    }

    /** The price now is already on screen, so only a lower one needs an alert. */
    static void settle(Map<String, Object> w) { w.put("told", !reasons(w).isEmpty() && yes(w, "in_stock", true) ? num(w, "price") : null); }

    static Map<String, Object> start(String url, Map<String, Object> found, Double target, String today) {
        Map<String, Object> w = new LinkedHashMap<>(found);
        w.putAll(map("url", url, "target", target, "usual", num(found, "price"), "checked", today, "error", "", "fails", 0.0));
        settle(w);
        return w;
    }

    /** Saves a new check. Returns "deal" or "trouble" when it deserves an alert, else null. */
    static String update(Map<String, Object> w, Object answer, String today) {
        if (answer instanceof Unreadable) {
            w.put("error", ((Unreadable) answer).getMessage());
            if (today.equals(str(w, "failed_on"))) return null;
            w.put("fails", whole(w, "fails") + 1.0);
            w.put("failed_on", today);
            return whole(w, "fails") == 3 ? "trouble" : null;
        }
        Map<String, Object> a = obj(answer);
        if (!str(a, "currency").equals(str(w, "currency"))) { w.put("usual", num(a, "price")); w.put("told", null); }
        w.putAll(a);
        w.putAll(map("checked", today, "error", "", "fails", 0.0, "failed_on", null, "usual", Math.max(num(w, "usual"), num(w, "price"))));
        if (reasons(w).isEmpty()) { w.put("told", null); return null; }
        if (yes(w, "in_stock", true) && (num(w, "told") == null || num(w, "price") < num(w, "told"))) {
            w.put("told", num(w, "price"));
            return "deal";
        }
        return null;
    }
}
