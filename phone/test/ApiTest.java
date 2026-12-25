package my.assistant.logic;

import static my.assistant.logic.Json.*;

import java.io.IOException;
import java.time.*;
import java.util.*;

/** How the app behaves over time, with a pretend clock and pretend shops. */
public class ApiTest {
    static String file;
    static int plans, passed;
    static LocalDateTime now = LocalDateTime.parse("2026-12-24T10:00:00");
    static double price = 20;
    static boolean offline;

    static Api open() {
        Api a = new Api(new Api.Host() {
            public String load() { return file; }
            public void save(String t) { file = t; }
            public void damaged(String t) { passed += 100; }
            public void planAgain() { plans++; }
            public Map<String, Object> status() { return map("notify", true, "battery", true); }
            public String act(String w, String t, String s) { return null; }
            public String lock(String t) { return "L" + new StringBuilder(t).reverse(); }
            public String unlock(String t) { return new StringBuilder(t.substring(1)).reverse().toString(); }
            public String clipboard() { return "Hi Ann,\n\nYes, we ship to Canada. Shipping is [price].\n\nSam"; }
        });
        a.clock = new Clock() {
            public ZoneId getZone() { return ZoneId.of("America/New_York"); }
            public Clock withZone(ZoneId z) { return this; }
            public Instant instant() { return now.atZone(getZone()).toInstant(); }
        };
        return a;
    }
    static void ok(boolean b, String what) { if (!b) throw new AssertionError(what); passed++; }
    static void at(String t) { now = LocalDateTime.parse("2026-12-" + t); }
    static Object good(Api a, String what, Object... args) { Map<String, Object> r = a.ask(what, map(args)); ok(yes(r, "ok", false), what + ": " + r); return r.get("value"); }
    static String bad(Api a, String what, Object... args) { Map<String, Object> r = a.ask(what, map(args)); ok(!yes(r, "ok", true), what + " should fail"); return str(r, "error"); }
    static LocalDateTime when(long ms) { return LocalDateTime.ofInstant(Instant.ofEpochMilli(ms), ZoneId.of("America/New_York")); }
    static List<Object> days(int... d) { List<Object> l = new ArrayList<>(); for (int i : d) l.add((double) i); return l; }

    public static void main(String[] x) {
        Web.fetcher = (url, s) -> {
            if (offline) throw new IOException("no internet");
            if (url.contains("suggest.json")) return new Web.Page("{\"resources\":{\"results\":{\"products\":[{\"title\":\"Basswood blocks casting resin\",\"url\":\"/products/a\",\"price\":\"" + price + "\",\"available\":true}]}}}", url);
            if (url.contains("/products/a.js")) return new Web.Page("{\"title\":\"Resin\",\"variants\":[{\"id\":1,\"title\":\"x\",\"price\":" + price * 100 + ",\"available\":true}]}", url);
            throw new Web.Refused(404);
        };
        Api a = open();
        ok(bad(a, "save_task", "name", " ", "every", 15.0, "start", "09:00", "end", "17:00", "days", days(0)).contains("name"), "name");
        ok(bad(a, "save_task", "name", "a", "every", 15.0, "start", "09:00", "end", "09:00", "days", days(0)).contains("later"), "end");
        ok(bad(a, "save_task", "name", "a", "every", null, "start", "09:00", "end", "10:00", "days", days(0)).contains("minutes"), "minutes");
        ok(bad(a, "save_task", "name", "a", "every", 0.0, "start", "09:00", "end", "", "days", days(), "date", "2026-12-24").contains("passed"), "past");
        good(a, "save_task", "name", "stand up", "every", 15.0, "start", "09:00", "end", "17:00", "days", days(0, 1, 2, 3, 4, 5, 6), "date", null);
        ok(a.due().isEmpty() && when(a.nextAlarm()).toString().equals("2026-12-24T10:15"), "first alarm");
        at("24T10:15:00"); List<Map<String, Object>> due = a.due();
        ok(due.size() == 1 && str(due.get(0), "text").equals("10:15 AM  \u00b7  Every 15 minutes until 5:00 PM"), "due " + due);
        ok(a.due().isEmpty(), "only once");
        double id = num(due.get(0), "id");
        a = open();
        ok(a.due().isEmpty() && when(a.nextAlarm()).toString().equals("2026-12-24T10:30"), "after a restart");
        good(a, "snooze", "id", id, "minutes", 5.0);
        ok(when(a.nextAlarm()).toString().equals("2026-12-24T10:20"), "snooze");
        at("24T10:20:01"); ok(a.due().size() == 1 && when(a.nextAlarm()).toString().equals("2026-12-24T10:30"), "after snooze");
        good(a, "done", "id", id);
        ok(a.active().isEmpty() && when(a.nextAlarm()).toString().equals("2026-12-25T09:00"), "done until tomorrow");
        for (String t : new String[]{"24T10:30:00", "24T12:00:00", "24T23:59:00"}) { at(t); ok(a.due().isEmpty(), "stays quiet " + t); }
        at("25T09:00:00"); ok(a.due().size() == 1, "next morning");
        at("25T14:07:00"); ok(a.due().size() == 1, "phone was off: one reminder, not many"); ok(a.due().isEmpty(), "not again");
        good(a, "toggle", "id", id); ok(a.nextAlarm() == 0 && a.active().isEmpty(), "off");
        good(a, "delete_task", "id", id); ok(bad(a, "done", "id", id).contains("no longer"), "deleted");

        at("26T08:00:00"); ok(when(a.nextDaily()).toString().equals("2026-12-26T09:00"), "daily time");
        good(a, "add_watch", "url", "https://shop.com/products/a", "target", ""); ok(bad(a, "add_watch", "url", "shop.com/products/a", "target", "").contains("already"), "twice");
        ok(bad(a, "add_watch", "url", "https://shop.com", "target", "").contains("front page") && bad(a, "add_watch", "url", "https://shop.com/products/b", "target", "").contains("no longer exists"), "bad links");
        at("26T09:00:00"); offline = true; Map<String, Object> r = a.daily();
        ok(yes(r, "offline", false) && a.dailyDue(), "offline does not count as today's check");
        offline = false; r = a.daily();
        ok(!a.dailyDue() && list(r, "alerts").size() == 1 && str(r, "text").contains("8 new"), "daily " + r);
        ok(when(a.nextDaily()).toString().equals("2026-12-27T09:00"), "next daily");
        at("27T09:00:00"); price = 15; a = open(); r = a.daily();
        ok(str(r, "text").contains("0 new, 8 cheaper") && str(obj(list(r, "alerts").get(0)), "title").equals("Price drop: $15.00"), "cheaper " + r);
        ok(list(obj(obj(good(a, "state")).get("today")), "rows").size() == 8, "today's finds");
        at("28T09:00:00"); ok(list(a.daily(), "alerts").isEmpty(), "same price, no alert again");

        good(a, "search", "name", "Basswood  blocks 2 lb"); price = 12; at("29T10:00:00");
        String say = str(obj(good(a, "search", "name", "basswood blocks 2 LB")), "text"); ok(say.contains("Since Dec 28: 0 new, 13 cheaper"), say);
        good(a, "daily_item", "name", "Basswood blocks 2 lb", "on", true);
        ok(good(a, "save_item", "old", "Basswood blocks 2 lb", "name", "Basswood", "phrases", "Basswood blocks", "skip", "", "sites", "a.com\nb.com", "max_price", "$30").equals("Basswood"), "rename");
        ok(bad(a, "save_item", "old", "Basswood", "name", "Wood pieces", "sites", "a.com").contains("already") && bad(a, "save_item", "old", "Basswood", "name", "Basswood", "sites", "a.com", "max_price", "cheap").contains("price"), "edit checks");
        good(a, "delete_item", "name", "Basswood");
        good(a, "add_site", "site", "https://www.Shop.com/some/page", "phrase", "resin"); ok(bad(a, "add_site", "site", "shop.com").contains("already") && bad(a, "add_site", "site", "not a site").contains("address"), "sites");
        good(a, "save_message", "old", null, "name", "Hi", "text", "x"); ok(bad(a, "save_message", "old", null, "name", "hi", "text", "x").contains("already"), "messages"); good(a, "delete_message", "name", "Hi");
        good(a, "search_time", "time", "07:30"); ok(plans > 8, "plans"); a = open(); ok(str(obj(good(a, "state")), "search_time").equals("07:30"), "kept");
        int before = passed; file = "{broken"; ok(yes(open().ask("state", map()), "ok", false) && passed > before + 99, "damaged file set aside");
        System.out.println("API OK");
    }
}
