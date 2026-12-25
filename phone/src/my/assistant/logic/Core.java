package my.assistant.logic;

import static my.assistant.logic.Json.*;

import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.regex.*;

/** Reminder rules, saved data, and the rules for what counts as a match. The same rules as the computer app. */
public final class Core {
    private Core() {}

    public static final int KEEP = 8;
    static final List<String> MORE_SHOPS = Arrays.asList("houstonacrylic.com", "www.delviesplastics.com",
            "www.inventables.com", "makerstock.com", "www.falkendesign.com");

    private static List<Object> words(String... w) { return new ArrayList<>(Arrays.asList((Object[]) w)); }

    static List<Map<String, Object>> starters() {
        List<Map<String, Object>> l = new ArrayList<>();
        l.add(map("name", "Plastic for molding", "phrases", words("moldable plastic", "thermoplastic", "casting resin"),
                "skip", words("wax", "rubber", "silicone", "plaster", "armature", "glove", "mask", "how to use"), "max_price", null,
                "sites", words("www.cosplaysupplies.com", "www.alumilite.com", "www.sculpturesupply.com", "www.brickintheyard.com")));
        l.add(map("name", "Wood pieces", "phrases", words("wood blocks", "wood shapes", "basswood"),
                "skip", words("rasp", "plugs", "knife", "drawknife", "spokeshave"), "max_price", null,
                "sites", words("woodpeckerscrafts.com", "www.craftparts.com", "www.bearwood.com", "www.woodcraft.com")));
        return l;
    }

    public static Map<String, Object> defaults() {
        List<Object> notes = new ArrayList<>();
        notes.add(map("name", "Is it in stock?", "text", "Hello,\n\nIs {product} in stock, and how soon could it ship?\n\n{link}\n\nThank you!"));
        notes.add(map("name", "Shipping cost", "text", "Hello,\n\nI'm interested in {product}, listed at {price}. How much would shipping be to my zip code, [zip code]?\n\n{link}\n\nThank you!"));
        notes.add(map("name", "Custom size or bulk", "text", "Hello,\n\nCould I get {product} in this size: [size]? I would need [how many]. Do you have a lower price for that many?\n\n{link}\n\nThank you!"));
        return map("tasks", new ArrayList<>(), "next_id", 1.0, "items", starters(), "search_time", "09:00", "last_search", "",
                "finds", new LinkedHashMap<>(), "watches", new ArrayList<>(), "my_sites", new ArrayList<>(), "messages", notes,
                "serpapi_key", "", "mail_accounts", new ArrayList<>(), "business_facts", "");
    }

    // ---------- reminders ----------

    private static final DateTimeFormatter CLOCK = DateTimeFormatter.ofPattern("h:mm a", Locale.US);
    public static String showTime(LocalTime t) { return CLOCK.format(t); }
    public static String showTime(String hhmm) { return showTime(LocalTime.parse(hhmm)); }

    static boolean runsOn(Map<String, Object> t, LocalDate day) {
        if (str(t, "date") != null) return str(t, "date").equals(day.toString());
        for (Object d : Json.<Object>list(t, "days")) if (((Number) d).intValue() == day.getDayOfWeek().getValue() - 1) return true;
        return false;
    }

    static LocalDateTime latestSlot(Map<String, Object> t, LocalDateTime now) {
        if (!runsOn(t, now.toLocalDate())) return null;
        LocalDateTime start = now.toLocalDate().atTime(LocalTime.parse(str(t, "start")));
        if (now.isBefore(start)) return null;
        int every = whole(t, "every");
        if (every == 0) return start;
        LocalDateTime end = now.toLocalDate().atTime(LocalTime.parse(str(t, "end")));
        LocalDateTime upto = now.isBefore(end) ? now : end;
        return start.plusMinutes(Duration.between(start, upto).toMinutes() / every * every);
    }

    static boolean doneToday(Map<String, Object> t, LocalDateTime now) { return now.toLocalDate().toString().equals(str(t, "done_on")); }

    public static boolean isDue(Map<String, Object> t, LocalDateTime now) {
        if (!yes(t, "on", true) || doneToday(t, now)) return false;
        if (str(t, "snooze") != null) return !now.isBefore(LocalDateTime.parse(str(t, "snooze")));
        LocalDateTime slot = latestSlot(t, now);
        return slot != null && slot.isAfter(LocalDateTime.parse(str(t, "last")));
    }

    public static void markReminded(Map<String, Object> t, LocalDateTime now) { t.put("last", now.toString()); t.put("snooze", null); }

    public static LocalDateTime nextTime(Map<String, Object> t, LocalDateTime now) {
        if (!yes(t, "on", true)) return null;
        boolean done = doneToday(t, now);
        if (str(t, "snooze") != null && !done) {
            LocalDateTime s = LocalDateTime.parse(str(t, "snooze"));
            return s.isBefore(now) ? now : s;
        }
        LocalDate today = now.toLocalDate(), one = str(t, "date") == null ? null : LocalDate.parse(str(t, "date"));
        for (int n = 0; n < (one == null ? 8 : 1); n++) {
            LocalDate day = one == null ? today.plusDays(n) : one;
            if (day.isBefore(today) || !runsOn(t, day) || day.equals(today) && done) continue;
            int every = whole(t, "every");
            LocalDateTime slot = day.atTime(LocalTime.parse(str(t, "start")));
            LocalDateTime end = every == 0 ? slot : day.atTime(LocalTime.parse(str(t, "end")));
            if (!slot.isAfter(now) && every != 0) slot = slot.plusMinutes((Duration.between(slot, now).toMinutes() / every + 1) * every);
            if (slot.isAfter(now) && !slot.isAfter(end)) return slot;
        }
        return null;
    }

    public static String everyLabel(int m) {
        if (m == 0) return "Just once";
        if (m % 60 == 0) return m == 60 ? "Every hour" : "Every " + m / 60 + " hours";
        return m == 1 ? "Every minute" : "Every " + m + " minutes";
    }

    public static boolean searchDue(Map<String, Object> data, LocalDateTime now) {
        return !now.toLocalDate().toString().equals(str(data, "last_search"))
                && !now.toLocalTime().isBefore(LocalTime.parse(str(data, "search_time")));
    }

    // ---------- matching ----------

    static String low(String s) { return s.toLowerCase(Locale.ROOT); }

    static Double priceOf(Object v) {
        if (v instanceof Number) return ((Number) v).doubleValue();
        try { return v == null ? null : Double.valueOf(v.toString().replace(",", "").trim()); } catch (NumberFormatException e) { return null; }
    }

    private static final Pattern WORD = Pattern.compile("[\\p{L}\\p{N}_]+");

    static boolean hasWords(String text, String phrase) {
        Matcher m = WORD.matcher(low(phrase));
        String t = low(text);
        boolean any = false;
        while (m.find()) {
            any = true;
            String w = m.group();
            if (w.length() > 3 && w.endsWith("s")) w = w.substring(0, w.length() - 1);
            if (!Pattern.compile("(?<![\\p{L}\\p{N}_])" + Pattern.quote(w)).matcher(t).find()) return false;
        }
        return any;
    }

    private static final String SIZE = "(?:lbs?|pounds?|oz|ounces?|kgs?|kilograms?|g|grams?|inch(?:es)?|in|ft|mm|cm|pack|count|ct|pcs)";
    private static final String ONE = "\\d[\\d./]*\\s*-?\\s*(?:\"|'|" + SIZE + "\\b)?";
    private static final Pattern SIZES = Pattern.compile("(?<!\\w)" + ONE + "(?:\\s*x\\s*" + ONE + ")+", Pattern.CASE_INSENSITIVE);
    private static final Pattern AMOUNT = Pattern.compile("\\b\\d[\\d./]*\\s*-?\\s*(?:" + SIZE + "\\b|\"|')", Pattern.CASE_INSENSITIVE);

    static String withoutSize(String q) {
        String plain = Web.tidy(AMOUNT.matcher(SIZES.matcher(q).replaceAll(" ")).replaceAll(" "));
        String first = Pattern.compile("\\s+for\\s+", Pattern.CASE_INSENSITIVE).split(plain, 2)[0].trim();
        return !first.isEmpty() ? first : !plain.isEmpty() ? plain : q;
    }

    private static final Set<String> SMALL = new HashSet<>(Arrays.asList("for", "the", "and", "a", "of", "with"));

    static boolean matches(String title, String query) {
        Matcher m = Pattern.compile("[a-z0-9]+").matcher(low(withoutSize(query)));
        int all = 0, hit = 0;
        while (m.find()) if (!SMALL.contains(m.group())) { all++; if (hasWords(title, m.group())) hit++; }
        return all == 0 || hit >= 0.6 * all;
    }

    static boolean wanted(Map<String, Object> item, Map<String, Object> hit) {
        String title = str(hit, "title");
        for (Object w : Json.<Object>list(item, "skip")) if (hasWords(title, w.toString())) return false;
        if (yes(item, "strict", false)) {
            boolean ok = false;
            for (Object p : Json.<Object>list(item, "phrases")) ok |= matches(title, p.toString());
            if (!ok) return false;
        }
        Double price = num(hit, "price"), limit = num(item, "max_price");
        if (price != null && price == 0) return false;
        return limit == null || price == null || price <= limit;
    }

    // ---------- searches ----------

    static String addressOf(String site) { return site.contains("://") ? site.trim() : "https://" + site.trim(); }

    /** The shop when the text is a whole site, or null when it is one page of a site. */
    static String shopOf(String site) {
        Matcher m = Pattern.compile("^https?://([^/?#]+)/?$").matcher(addressOf(site));
        return m.find() ? m.group(1) : null;
    }

    public static String hostOf(String site) {
        String h = low(addressOf(site).replaceFirst("^[a-zA-Z]+://", "").split("[/?#]")[0]);
        return h.startsWith("www.") ? h.substring(4) : h;
    }

    static Map<String, Object> simpleItem(String name, Map<String, Object> data) {
        Set<Object> sites = new LinkedHashSet<>();
        List<Map<String, Object>> all = starters();
        all.addAll(Json.<Map<String, Object>>list(data, "items"));
        for (Map<String, Object> i : all) for (Object s : Json.<Object>list(i, "sites")) if (shopOf(s.toString()) != null) sites.add(s);
        sites.addAll(MORE_SHOPS);
        return map("name", name, "phrases", words(withoutSize(name)), "skip", new ArrayList<>(), "max_price", null,
                "sites", new ArrayList<>(sites), "strict", true);
    }

    static Map<String, Object> byName(List<Map<String, Object>> l, String name) {
        for (Map<String, Object> i : l) if (str(i, "name").equalsIgnoreCase(name)) return i;
        return null;
    }

    static Map<String, Object> addSearch(Map<String, Object> data, String name) {
        List<Map<String, Object>> items = list(data, "items");
        Map<String, Object> old = byName(items, name);
        if (old != null) return old;
        Map<String, Object> item = simpleItem(name, data);
        item.put("daily", false);
        items.add(0, item);
        int kept = 0;
        for (Iterator<Map<String, Object>> it = items.iterator(); it.hasNext();)
            if (!yes(it.next(), "daily", true) && ++kept > KEEP) it.remove();
        return item;
    }

    static Map<String, Object> withMine(Map<String, Object> item, List<Object> mine) {
        Set<String> have = new HashSet<>();
        List<Object> sites = new ArrayList<>(Json.<Object>list(item, "sites"));
        for (Object s : sites) have.add(hostOf(s.toString()));
        for (Object s : mine) if (have.add(hostOf(s.toString()))) sites.add(s);
        Map<String, Object> copy = new LinkedHashMap<>(item);
        copy.put("sites", sites);
        return copy;
    }

    static String money(Double v) { return v == null ? "" : String.format(Locale.US, "$%,.2f", v); }

    /** Puts a note on each row saying what changed since an earlier day. Returns that day, or null. */
    static String compare(Map<String, Object> item, List<Map<String, Object>> rows, String today) {
        if (!today.equals(str(item, "last_on"))) {
            item.put("before", item.get("last"));
            item.put("before_on", item.get("last_on"));
        }
        Map<String, Object> prices = new LinkedHashMap<>(), before = obj(item.get("before"));
        for (Map<String, Object> r : rows) if (num(r, "price") != null) prices.put(str(r, "shop") + "|" + str(r, "title"), num(r, "price"));
        boolean same = !Collections.disjoint(before.keySet(), prices.keySet());
        for (Map<String, Object> r : rows) {
            Double now = num(prices, str(r, "shop") + "|" + str(r, "title")), was = num(before, str(r, "shop") + "|" + str(r, "title"));
            r.put("note", !same || now == null ? "" : was == null ? "New" : now < was ? "Cheaper, was " + money(was)
                    : now > was ? "Went up, was " + money(was) : "");
        }
        if (!prices.isEmpty()) { item.put("last", prices); item.put("last_on", today); }
        return same ? str(item, "before_on") : null;
    }

    /** Adds results to the saved finds. Returns {new, cheaper}. */
    static int[] merge(Map<String, Object> data, List<Shops.Answer> results, String today) {
        Map<String, Object> finds = obj(data.get("finds"));
        data.put("finds", finds);
        Set<String> fresh = new HashSet<>(), cheaper = new HashSet<>();
        for (Shops.Answer a : results) for (Map<String, Object> hit : a.hits) {
            if (!wanted(a.item, hit)) continue;
            String key = str(a.item, "name") + "|" + str(hit, "url");
            Map<String, Object> old = finds.containsKey(key) ? obj(finds.get(key)) : null, e = new LinkedHashMap<>(hit);
            e.put("item", str(a.item, "name"));
            e.put("site", hostOf(a.site));
            e.put("first", old == null ? today : old.get("first"));
            e.put("last", today);
            e.put("was", old == null ? null : old.get("was"));
            e.put("changed", old == null ? null : old.get("changed"));
            Double now = num(hit, "price"), was = old == null ? null : num(old, "price");
            if (old == null) fresh.add(key);
            else if (now != null && was != null && !now.equals(was)) {
                e.put("was", was);
                e.put("changed", today);
                if (now < was) cheaper.add(key);
            }
            finds.put(key, e);
        }
        String oldest = LocalDate.parse(today).minusDays(90).toString();
        for (Iterator<Object> it = finds.values().iterator(); it.hasNext();) if (str(obj(it.next()), "last").compareTo(oldest) < 0) it.remove();
        return new int[]{fresh.size(), cheaper.size()};
    }
}
