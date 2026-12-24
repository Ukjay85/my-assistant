package my.assistant.logic;

import static my.assistant.logic.Json.*;

import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;

/** Everything the screens can ask for. All saved data is read and changed here, one change at a time. */
public final class Api {
    /** What the phone itself has to do. */
    public interface Host {
        String load();
        void save(String text);
        /** Set a file that cannot be read aside. */
        void damaged(String text);
        /** Tasks or the daily time changed, so set the next alarm and daily check again. */
        void planAgain();
        /** Permissions and such, for the screens. */
        Map<String, Object> status();
        /** Open a page, copy, and so on. Returns what to tell the person, or null. */
        String act(String what, String text, String subject);
    }

    private final Host host;
    private final Map<String, Object> data;
    private boolean checking;
    private String todayText = "";
    /** Tests can move the clock. */
    public Clock clock = Clock.systemDefaultZone();

    public Api(Host host) {
        this.host = host;
        data = Core.defaults();
        String saved = host.load();
        if (saved != null) try {
            Object v = Json.parse(saved);
            if (!(v instanceof Map)) throw new IllegalArgumentException();
            data.putAll(obj(v));
        } catch (IllegalArgumentException e) {
            host.damaged(saved);
        }
    }

    private LocalDateTime now() { return LocalDateTime.now(clock).withNano(0); }
    private String today() { return now().toLocalDate().toString(); }
    private void store() { host.save(Json.write(data)); }
    private List<Map<String, Object>> all(String k) { return list(data, k); }

    // ---------- reminders, used by the alarm ----------

    /** The tasks to remind about now. They are marked as reminded. */
    public synchronized List<Map<String, Object>> due() {
        LocalDateTime now = now();
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> t : all("tasks")) if (Core.isDue(t, now)) {
            Core.markReminded(t, now);
            int every = whole(t, "every");
            out.add(map("id", t.get("id"), "name", t.get("name"), "text", Core.showTime(now.toLocalTime())
                    + (every == 0 ? "" : "  \u00b7  " + Core.everyLabel(every) + " until " + Core.showTime(str(t, "end")))));
        }
        if (!out.isEmpty()) store();
        return out;
    }

    /** The tasks whose reminders may stay on screen. */
    public synchronized Set<Integer> active() {
        Set<Integer> out = new HashSet<>();
        for (Map<String, Object> t : all("tasks")) if (yes(t, "on", true) && !Core.doneToday(t, now())) out.add(whole(t, "id"));
        return out;
    }

    /** When the next reminder is, in milliseconds, or 0. */
    public synchronized long nextAlarm() {
        LocalDateTime first = null, now = now();
        for (Map<String, Object> t : all("tasks")) {
            LocalDateTime n = Core.nextTime(t, now);
            if (n != null && (first == null || n.isBefore(first))) first = n;
        }
        return first == null ? 0 : first.atZone(clock.getZone()).toInstant().toEpochMilli();
    }

    /** When the daily check should run next, in milliseconds. */
    public synchronized long nextDaily() {
        LocalDateTime now = now(), at = now.toLocalDate().atTime(LocalTime.parse(str(data, "search_time")));
        if (Core.searchDue(data, now)) at = now;
        else if (!at.isAfter(now)) at = at.plusDays(1);
        return at.atZone(clock.getZone()).toInstant().toEpochMilli();
    }

    public synchronized boolean dailyDue() { return Core.searchDue(data, now()); }

    private Map<String, Object> task(Object id) throws Shops.Problem {
        for (Map<String, Object> t : all("tasks")) if (((Number) t.get("id")).intValue() == ((Number) id).intValue()) return t;
        throw new Shops.Problem("That task is no longer there.");
    }

    // ---------- the daily check ----------

    /** Search the daily items and check watched products. Null when a check is already running. */
    public Map<String, Object> daily() {
        List<Map<String, Object>> items = new ArrayList<>();
        List<String> urls = new ArrayList<>();
        synchronized (this) {
            if (checking) return null;
            checking = true;
            for (Map<String, Object> i : all("items")) if (yes(i, "daily", true)) items.add(Core.withMine(copy(i), new ArrayList<>(all("my_sites"))));
            for (Map<String, Object> w : all("watches")) urls.add(str(w, "url"));
        }
        try {
            List<Shops.Answer> found = Shops.searchAll(items);
            Map<String, Object> prices = Watch.readAll(urls);
            synchronized (this) { return finish(found, prices); }
        } finally {
            synchronized (this) { checking = false; }
        }
    }

    private Map<String, Object> finish(List<Shops.Answer> found, Map<String, Object> prices) {
        String clockText = Core.showTime(now().toLocalTime());
        boolean reached = found.isEmpty() && prices.isEmpty();
        Set<String> failed = new TreeSet<>();
        for (Shops.Answer a : found) if (a.error == null) reached = true; else failed.add(Core.hostOf(a.site));
        for (Object p : prices.values()) reached |= !(p instanceof Watch.Unreadable) || !((Watch.Unreadable) p).offline;
        if (!reached) {
            todayText = "No web page could be reached at " + clockText + ". Check the internet connection.";
            return map("offline", true, "text", todayText, "alerts", new ArrayList<>());
        }
        List<Shops.Answer> keep = new ArrayList<>();
        for (Shops.Answer a : found) {  // a search may have been changed or removed meanwhile
            Map<String, Object> i = Core.byName(all("items"), str(a.item, "name"));
            if (i != null && yes(i, "daily", true)) keep.add(a);
        }
        int[] n = Core.merge(data, keep, today());
        data.put("last_search", today());
        todayText = "Checked today at " + clockText + ": " + n[0] + " new, " + n[1] + " cheaper."
                + (failed.isEmpty() ? "" : " Could not read: " + String.join(", ", failed) + ".");
        List<Object> alerts = priceAlerts(prices);
        if (n[0] + n[1] > 0) alerts.add(map("title", "Daily search", "text", n[0] + " new and " + n[1] + " cheaper finds", "page", "search"));
        store();
        host.planAgain();
        return map("offline", false, "text", todayText, "alerts", alerts);
    }

    private List<Object> priceAlerts(Map<String, Object> prices) {
        List<Object> alerts = new ArrayList<>();
        for (Map<String, Object> w : all("watches")) {
            if (!prices.containsKey(str(w, "url"))) continue;
            String news = Watch.update(w, prices.get(str(w, "url")), today());
            if ("deal".equals(news)) alerts.add(map("title", "Price drop: " + cost(w, num(w, "price")), "text", str(w, "title"), "page", "watch"));
            if ("trouble".equals(news)) alerts.add(map("title", "A watched product cannot be checked", "text", str(w, "title") + "\n" + str(w, "error"), "page", "watch"));
        }
        return alerts;
    }

    // ---------- what the screens show ----------

    private static Map<String, Object> copy(Map<String, Object> m) { return obj(Json.parse(Json.write(m))); }

    private static String cost(Map<String, Object> w, Double v) {
        return "USD".equals(str(w, "currency")) ? Core.money(v) : Core.money(v).replace("$", "") + " " + str(w, "currency");
    }

    private static final String[] DAYS = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"};

    private static String dayLabel(Map<String, Object> t) {
        if (str(t, "date") != null) return LocalDate.parse(str(t, "date")).format(DateTimeFormatter.ofPattern("EEE, MMM d, yyyy", Locale.US));
        List<Integer> d = new ArrayList<>();
        for (Object o : Json.<Object>list(t, "days")) d.add(((Number) o).intValue());
        Collections.sort(d);
        if (d.size() == 7) return "Every day";
        if (d.equals(Arrays.asList(0, 1, 2, 3, 4))) return "Weekdays";
        if (d.equals(Arrays.asList(5, 6))) return "Weekends";
        List<String> names = new ArrayList<>();
        for (int i : d) names.add(DAYS[i]);
        return String.join(", ", names);
    }

    private Map<String, Object> taskView(Map<String, Object> t) {
        LocalDateTime now = now(), next = Core.nextTime(t, now);
        boolean on = yes(t, "on", true), done = Core.doneToday(t, now);
        String note = !on ? "Off" : done ? (str(t, "date") == null ? "Done until tomorrow" : "Done") : next == null ? "Finished"
                : "Next: " + (next.toLocalDate().equals(now.toLocalDate()) ? "" : DAYS[next.getDayOfWeek().getValue() - 1] + " ") + Core.showTime(next.toLocalTime());
        int every = whole(t, "every");
        Map<String, Object> v = copy(t);
        v.putAll(map("note", note, "detail", Core.everyLabel(every) + "  \u00b7  " + Core.showTime(str(t, "start"))
                + (every == 0 ? "" : " to " + Core.showTime(str(t, "end"))) + "  \u00b7  " + dayLabel(t),
                "done", on && done, "can_finish", on && !done && next != null, "faded", !on || done || next == null));
        return v;
    }

    private Map<String, Object> watchView(Map<String, Object> w) {
        List<String> why = Watch.reasons(w);
        double usual = Math.max(num(w, "usual"), num(w, "was") == null ? 0 : num(w, "was"));
        String note = !yes(w, "in_stock", true) ? "Out of stock" : why.contains("target") ? "Target reached" : !why.isEmpty() ? "On sale" : "";
        String detail = Core.hostOf(str(w, "url")) + (usual > num(w, "price") ? "  \u00b7  Usually " + cost(w, usual) : "") + "  \u00b7  "
                + (num(w, "target") != null ? "Target " + cost(w, num(w, "target")) : "Any discount") + "  \u00b7  Checked " + str(w, "checked");
        return map("url", str(w, "url"), "title", str(w, "title"), "price", cost(w, num(w, "price")), "note", note, "detail", detail,
                "target", num(w, "target"), "error", str(w, "error"));
    }

    private List<Map<String, Object>> todays() {
        List<Map<String, Object>> cheaper = new ArrayList<>(), fresh = new ArrayList<>();
        Set<String> own = new HashSet<>();
        for (Object s : Json.<Object>list(data, "my_sites")) own.add(Core.hostOf(s.toString()));
        for (Object o : obj(data.get("finds")).values()) {
            Map<String, Object> f = obj(o), item = Core.byName(all("items"), str(f, "item"));
            if (item == null || !yes(item, "daily", true) || !yes(f, "in_stock", true) || !today().equals(str(f, "last")) || !Core.wanted(item, f)) continue;
            Double p = num(f, "price"), was = num(f, "was");
            boolean less = today().equals(str(f, "changed")) && p != null && was != null && p < was;
            if (!less && !today().equals(str(f, "first"))) continue;
            (less ? cheaper : fresh).add(map("title", str(f, "title"), "url", str(f, "url"), "price", p, "shop", str(f, "site"),
                    "mine", own.contains(str(f, "site")), "note", less ? "Cheaper, was " + Core.money(was) : "New", "item", str(f, "item")));
        }
        Comparator<Map<String, Object>> by = Comparator.comparing(r -> str(r, "item") + "|" + Core.low(str(r, "title")));
        cheaper.sort(by);
        fresh.sort(by);
        cheaper.addAll(fresh);
        return cheaper;
    }

    private Map<String, Object> state() {
        List<Object> tasks = new ArrayList<>(), items = new ArrayList<>(), watches = new ArrayList<>();
        for (Map<String, Object> t : all("tasks")) tasks.add(taskView(t));
        for (Map<String, Object> w : all("watches")) watches.add(watchView(w));
        for (Map<String, Object> i : all("items")) items.add(map("name", i.get("name"), "daily", yes(i, "daily", true), "max_price", i.get("max_price"),
                "phrases", i.get("phrases"), "skip", i.get("skip"), "sites", i.get("sites")));
        List<Map<String, Object>> rows = todays();
        String text = checking ? "Checking your daily searches..." : !todayText.isEmpty() ? todayText
                : !rows.isEmpty() ? "New or cheaper today. Tap one to open its page."
                : today().equals(str(data, "last_search")) ? "Nothing new or cheaper today." : "Your daily searches show what is new or cheaper here.";
        return map("tasks", tasks, "items", items, "watches", watches, "messages", data.get("messages"), "my_sites", data.get("my_sites"),
                "today", map("rows", rows, "text", text), "checking", checking, "search_time", str(data, "search_time"),
                "key", !str(data, "serpapi_key").isEmpty(), "phone", host.status());
    }

    // ---------- requests from the screens ----------

    /** Returns {ok, value} or {ok: false, error}. */
    public Map<String, Object> ask(String what, Map<String, Object> a) {
        try {
            return map("ok", true, "value", answer(what, a));
        } catch (Shops.Problem e) {
            return map("ok", false, "error", e.getMessage());
        } catch (RuntimeException e) {
            return map("ok", false, "error", "Something went wrong (" + e.getClass().getSimpleName() + ").");
        }
    }

    private Object answer(String what, Map<String, Object> a) throws Shops.Problem {
        switch (what) {  // these use the internet, so they must not hold everything else up
            case "search": return search(str(a, "name"));
            case "check": { Map<String, Object> r = daily(); if (r == null) throw new Shops.Problem("A check is already running."); return r.get("text"); }
            case "add_site": return addSite(str(a, "site"), str(a, "phrase"));
            case "add_watch": return addWatch(str(a, "url"), price(str(a, "target")));
            case "check_watches": return checkWatches();
            case "save_key": return saveKey(str(a, "key").trim());
            case "act": return host.act(str(a, "what"), str(a, "text"), str(a, "subject"));
            default: synchronized (this) { return change(what, a); }
        }
    }

    private static Double price(String text) throws Shops.Problem {
        String t = text == null ? "" : text.trim().replaceFirst("^\\$", "").replace(",", "");
        if (t.isEmpty()) return null;
        if (!t.matches("\\d{1,7}(\\.\\d{1,2})?") || Double.parseDouble(t) <= 0) throw new Shops.Problem("Type a price like 25 or 19.99, or leave it empty.");
        return Double.valueOf(t);
    }

    private static List<Object> split(String text, String by) {
        Set<Object> out = new LinkedHashSet<>();
        for (String s : (text == null ? "" : text).split(by)) if (!s.trim().isEmpty()) out.add(s.trim());
        return new ArrayList<>(out);
    }

    private Object change(String what, Map<String, Object> a) throws Shops.Problem {
        String now = now().toString();
        Object answer = null;
        switch (what) {
            case "state": return state();
            case "save_task": saveTask(a); break;
            case "done": task(a.get("id")).putAll(map("done_on", today(), "snooze", null)); break;
            case "undo_done": task(a.get("id")).putAll(map("done_on", null, "last", now)); break;
            case "snooze": task(a.get("id")).put("snooze", now().plusMinutes(whole(a, "minutes")).toString()); break;
            case "toggle": { Map<String, Object> t = task(a.get("id")); t.putAll(map("on", !yes(t, "on", true), "snooze", null, "last", now)); break; }
            case "delete_task": all("tasks").remove(task(a.get("id"))); break;
            case "save_item": answer = saveItem(a); break;
            case "daily_item": {
                Map<String, Object> i = item(str(a, "name"));
                i.put("daily", yes(a, "on", true));
                if (!yes(a, "on", true)) forget(str(i, "name"));
                break;
            }
            case "delete_item": { Map<String, Object> i = item(str(a, "name")); all("items").remove(i); forget(str(i, "name")); break; }
            case "remove_site": Json.<Object>list(data, "my_sites").remove(str(a, "site")); break;
            case "target": { Map<String, Object> w = watch(str(a, "url")); w.put("target", price(str(a, "target"))); Watch.settle(w); break; }
            case "delete_watch": all("watches").remove(watch(str(a, "url"))); break;
            case "save_message": {
                String name = Web.tidy(str(a, "name")), text = str(a, "text").trim(), old = str(a, "old");
                Map<String, Object> m = old == null ? null : Core.byName(all("messages"), old), same = Core.byName(all("messages"), name);
                if (name.isEmpty()) throw new Shops.Problem("Type a short name for the button.");
                if (text.isEmpty()) throw new Shops.Problem("Type the message.");
                if (same != null && same != m) throw new Shops.Problem("You already have a saved message with that name.");
                if (m == null) { m = new LinkedHashMap<>(); all("messages").add(m); }
                m.putAll(map("name", name, "text", text));
                break;
            }
            case "delete_message": all("messages").remove(Core.byName(all("messages"), str(a, "name"))); break;
            case "search_time": data.put("search_time", LocalTime.parse(str(a, "time")).toString()); break;
            default: throw new Shops.Problem("Unknown request.");
        }
        store();
        host.planAgain();
        return answer;
    }

    private void forget(String item) {
        for (Iterator<Object> it = obj(data.get("finds")).values().iterator(); it.hasNext();) if (item.equals(str(obj(it.next()), "item"))) it.remove();
    }

    private Map<String, Object> item(String name) throws Shops.Problem {
        Map<String, Object> i = Core.byName(all("items"), name);
        if (i == null) throw new Shops.Problem("That search is no longer there.");
        return i;
    }

    private Map<String, Object> watch(String url) throws Shops.Problem {
        for (Map<String, Object> w : all("watches")) if (str(w, "url").equals(url)) return w;
        throw new Shops.Problem("That product is no longer there.");
    }

    private void saveTask(Map<String, Object> a) throws Shops.Problem {
        String name = str(a, "name").trim(), start = str(a, "start"), end = str(a, "end"), one = str(a, "date");
        Double every = num(a, "every");
        List<Object> days = list(a, "days");
        if (name.isEmpty()) throw new Shops.Problem("Give the task a name.");
        if (every == null || every < 0 || every > 1440 || every % 1 != 0) throw new Shops.Problem("Type a whole number of minutes, such as 15.");
        if (start.isEmpty() || every > 0 && end.isEmpty()) throw new Shops.Problem("Choose the start and stop times.");
        if (end.isEmpty()) end = start;
        if (every > 0 && end.compareTo(start) <= 0) throw new Shops.Problem("The stop time needs to be later than the start time.");
        if (one != null && one.isEmpty()) one = null;
        if (one == null && days.isEmpty()) throw new Shops.Problem("Choose at least one day, or pick a date.");
        Map<String, Object> fields = map("name", name, "days", days, "date", one, "start", start, "end", end, "every", every, "snooze", null, "last", now().toString());
        Map<String, Object> fresh = new LinkedHashMap<>(fields);
        fresh.putAll(map("on", true, "done_on", null));
        if (Core.nextTime(fresh, now()) == null) throw new Shops.Problem("That date and time have already passed.");
        if (a.get("id") != null) { task(a.get("id")).putAll(fields); return; }
        fresh.put("id", num(data, "next_id"));
        data.put("next_id", num(data, "next_id") + 1);
        all("tasks").add(fresh);
    }

    private String saveItem(Map<String, Object> a) throws Shops.Problem {
        Map<String, Object> i = item(str(a, "old"));
        String old = str(i, "name"), name = Web.tidy(str(a, "name"));
        if (name.isEmpty()) throw new Shops.Problem("Type what to look for.");
        Map<String, Object> same = Core.byName(all("items"), name);
        if (same != null && same != i) throw new Shops.Problem("You already have a search with that name.");
        List<Object> phrases = split(str(a, "phrases"), ","), sites = split(str(a, "sites"), "\\s+");
        if (phrases.isEmpty() || phrases.equals(Collections.singletonList(Core.withoutSize(old)))) phrases = split(Core.withoutSize(name), "\n");
        if (sites.isEmpty()) throw new Shops.Problem("Add at least one shop.");
        for (Object s : sites) site(s.toString());
        i.putAll(map("name", name, "phrases", phrases, "skip", split(str(a, "skip"), ","), "sites", sites, "max_price", price(str(a, "max_price"))));
        if (!old.equals(name)) {
            Map<String, Object> finds = new LinkedHashMap<>();
            for (Map.Entry<String, Object> e : obj(data.get("finds")).entrySet()) {
                boolean mine = old.equals(str(obj(e.getValue()), "item"));
                if (mine) obj(e.getValue()).put("item", name);
                finds.put(mine ? name + e.getKey().substring(old.length()) : e.getKey(), e.getValue());
            }
            data.put("finds", finds);
        }
        return name;
    }

    private static String site(String text) throws Shops.Problem {
        String url = Core.addressOf(text);
        if (!url.matches("(?i)https?://[^/?#\\s@]+\\.[^\\s]+")) throw new Shops.Problem("Type a site's address, such as interstateplastics.com.");
        return Core.low(url.replaceFirst("^[a-zA-Z]+://", "").split("[/?#]")[0]);
    }

    private Object search(String text) throws Shops.Problem {
        String name = Web.tidy(text == null ? "" : text), key;
        if (name.isEmpty()) throw new Shops.Problem("Type what you want to buy first.");
        Map<String, Object> copy;
        List<Object> mine;
        synchronized (this) {
            copy = copy(Core.addSearch(data, name));
            mine = new ArrayList<>(Json.<Object>list(data, "my_sites"));
            key = str(data, "serpapi_key");
            store();
        }
        List<Map<String, Object>> known = new ArrayList<>(), unknown = new ArrayList<>();
        String trouble = "", left = "";
        boolean web = false;
        if (!key.isEmpty()) try {
            Shops.find(yes(copy, "strict", false) ? str(copy, "name") : Json.<Object>list(copy, "phrases").get(0).toString(), key, copy, known, unknown);
            web = true;
            Integer n = Shops.searchesLeft(key);
            if (n != null) left = " Searches left: " + n + ".";
        } catch (Shops.Problem e) {
            if (!web) trouble = e.getMessage() + " These are from your shops instead. ";
        }
        List<String> failed = new ArrayList<>();
        Map<String, Object> shops = copy;
        if (web) { shops = new LinkedHashMap<>(copy); shops.put("sites", new ArrayList<>()); }
        unknown.addAll(Shops.lookUp(shops, mine, failed));
        unknown.sort(Shops.BY_PRICE);
        if (!web && unknown.isEmpty() && !failed.isEmpty()) throw new Shops.Problem(trouble + "The shops could not be reached. Check the internet connection.");
        List<Map<String, Object>> rows = new ArrayList<>(known);
        rows.addAll(unknown);
        String since;
        synchronized (this) {
            Map<String, Object> i = Core.byName(all("items"), str(copy, "name"));
            since = Core.compare(i == null ? copy : i, rows, today());
            store();
        }
        int stars = 0, fresh = 0, less = 0;
        for (Map<String, Object> r : rows) {
            if (yes(r, "mine", false)) stars++;
            if ("New".equals(str(r, "note"))) fresh++;
            if (str(r, "note").startsWith("Cheaper")) less++;
        }
        String say = trouble + (rows.isEmpty() ? "Nothing matched. Try fewer or simpler words." : rows.size() + " found, lowest price first.");
        if (since != null) say += " Since " + LocalDate.parse(since).format(DateTimeFormatter.ofPattern("MMM d", Locale.US)) + ": " + fresh + " new, " + less + " cheaper.";
        if (!known.isEmpty()) say += " Totals include shipping but not tax.";
        else if (!rows.isEmpty()) say += " Shipping is not included, and prices may be for the smallest size.";
        if (stars > 0) say += " " + stars + " from your sites (\u2605)" + (known.isEmpty() ? "." : ", without shipping.");
        return map("name", str(copy, "name"), "rows", rows, "text", say + left);
    }

    private Object addSite(String text, String phrase) throws Shops.Problem {
        String site = site(text.trim());
        synchronized (this) {
            for (Object s : Json.<Object>list(data, "my_sites")) if (Core.hostOf(s.toString()).equals(Core.hostOf(site))) throw new Shops.Problem("That site is already on your list.");
        }
        Map<String, Object> r = Shops.check(site, phrase == null || phrase.isEmpty() ? "wood" : Core.withoutSize(phrase));
        if (!yes(r, "ok", false)) throw new Shops.Problem(str(r, "text"));
        synchronized (this) {
            List<Object> mine = list(data, "my_sites");
            if (!mine.contains(str(r, "site"))) mine.add(str(r, "site"));
            store();
        }
        return str(r, "text");
    }

    private Object addWatch(String link, Double target) throws Shops.Problem {
        String url = Watch.cleanUrl(link == null ? "" : link);
        synchronized (this) {
            for (Map<String, Object> w : all("watches")) if (str(w, "url").equals(url)) throw new Shops.Problem("You are already watching that product.");
        }
        Map<String, Object> found;
        try { found = Watch.read(url); } catch (Watch.Unreadable e) { throw new Shops.Problem(e.getMessage()); }
        synchronized (this) {
            Map<String, Object> w = Watch.start(url, found, target, today());
            all("watches").add(0, w);
            store();
            return "Watching " + str(w, "title") + ", now " + cost(w, num(w, "price")) + ".";
        }
    }

    private Object checkWatches() {
        List<String> urls = new ArrayList<>();
        synchronized (this) { for (Map<String, Object> w : all("watches")) urls.add(str(w, "url")); }
        Map<String, Object> prices = Watch.readAll(urls);
        synchronized (this) {
            int deals = 0;
            for (Object a : priceAlerts(prices)) if (str(obj(a), "title").startsWith("Price drop")) deals++;
            store();
            return deals == 0 ? "Checked. No new discounts." : deals == 1 ? "1 product dropped in price." : deals + " products dropped in price.";
        }
    }

    private Object saveKey(String key) throws Shops.Problem {
        Integer left = key.isEmpty() ? null : Shops.searchesLeft(key);
        synchronized (this) { data.put("serpapi_key", key); store(); }
        return key.isEmpty() ? "Key removed." : "Key saved. Search now compares the whole web." + (left == null ? "" : " Searches left: " + left + ".");
    }
}
