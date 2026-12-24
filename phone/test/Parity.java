package my.assistant.logic;

import static my.assistant.logic.Json.*;

import java.nio.file.*;
import java.time.LocalDateTime;
import java.util.*;

/** Answers the questions parity.py writes, so both versions can be compared. */
public class Parity {
    public static void main(String[] a) throws Exception {
        List<Object> out = new ArrayList<>();
        for (Object q : (List<?>) Json.parse(new String(Files.readAllBytes(Paths.get(a[0])), "UTF-8"))) {
            List<?> l = (List<?>) q;
            Object x = l.get(1), y = l.size() > 2 ? l.get(2) : null;
            Object r;
            switch ((String) l.get(0)) {
                case "size": r = Core.withoutSize((String) x); break;
                case "match": r = Core.matches((String) x, (String) y); break;
                case "words": r = Core.hasWords((String) x, (String) y); break;
                case "ship": r = Shops.shippingCost((String) x, (Double) y); break;
                case "pound": r = Shops.perPound((String) x, (Double) y); break;
                case "html": r = Watch.fromHtml((String) x); break;
                case "links": { List<Object> o = new ArrayList<>(); for (String[] k : Web.links((String) x)) o.add(Arrays.asList(k)); r = o; break; }
                case "due": r = Core.isDue(obj(x), LocalDateTime.parse((String) y)); break;
                case "next": { LocalDateTime n = Core.nextTime(obj(x), LocalDateTime.parse((String) y)); r = n == null ? null : n.toString(); break; }
                case "price": { try { r = Watch.read((String) x); } catch (Watch.Unreadable e) { r = e.getMessage(); } break; }
                case "look": {
                    Map<String, Object> i = Core.simpleItem((String) x, Core.defaults());
                    List<Object> o = new ArrayList<>(); List<String> bad = new ArrayList<>();
                    for (Map<String, Object> h : Shops.lookUp(i, list(map("m", y), "m"), bad)) o.add(Arrays.asList(h.get("title"), h.get("price"), h.get("shop"), h.get("mine")));
                    r = map("rows", o, "failed", bad); break;
                }
                default: throw new IllegalArgumentException(l.get(0).toString());
            }
            out.add(r);
        }
        Files.write(Paths.get(a[1]), Json.write(out).getBytes("UTF-8"));
    }
}
