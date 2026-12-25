package my.assistant.logic;

import static my.assistant.logic.Json.*;

import com.sun.net.httpserver.*;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.Executors;

/** Runs the phone screens with the real logic in a browser on this computer. Args: port, assets folder, data file. */
public class Server {
    public static void main(String[] a) throws Exception {
        Path file = Paths.get(a[2]);
        Api api = new Api(new Api.Host() {
            public String load() { try { return Files.exists(file) ? new String(Files.readAllBytes(file), "UTF-8") : null; } catch (IOException e) { return null; } }
            public void save(String t) { try { Files.write(file, t.getBytes("UTF-8")); } catch (IOException e) { throw new UncheckedIOException(e); } }
            public void damaged(String t) {}
            public void planAgain() {}
            public Map<String, Object> status() { return map("notify", true, "battery", true); }
            public String act(String w, String t, String s) { System.out.println("ACT " + w + " | " + t + " | " + s); return w.equals("copy") ? "Copied." : null; }
            public String lock(String t) { return "L" + new StringBuilder(t).reverse(); }
            public String unlock(String t) { return new StringBuilder(t.substring(1)).reverse().toString(); }
            public String clipboard() { return "Hi Ann,\n\nYes, we ship to Canada. Shipping is [price].\n\nSam"; }
        });
        if (a.length > 3) {  // a pretend Gmail with a few emails
            FakeGmail g = new FakeGmail();
            g.boxes.put("shop@gmail.com", new ArrayList<>(Arrays.asList(new FakeGmail.Msg(5, false, MailTest.PLAIN.replace("=?utf-8?q?Caf=C3=A9_mold?=", "Shipping to Canada")), new FakeGmail.Msg(6, true, MailTest.HTML))));
            g.boxes.put("orders@gmail.com", new ArrayList<>(Arrays.asList(new FakeGmail.Msg(3, true, MailTest.PLAIN.replace("Ann Lee", "A customer with a very long name indeed").replace("=?utf-8?q?Caf=C3=A9_mold?=", "A long subject line about a broken corner on the sheet that arrived yesterday")))));
        }
        HttpServer s = HttpServer.create(new InetSocketAddress("127.0.0.1", Integer.parseInt(a[0])), 0);
        s.createContext("/", x -> {
            byte[] out;
            String path = x.getRequestURI().getPath(), type = "text/html";
            if (path.equals("/call")) {
                Map<String, Object> q = obj(Json.parse(new String(x.getRequestBody().readAllBytes(), "UTF-8")));
                out = Json.write(api.ask(str(q, "what"), obj(q.get("args")))).getBytes("UTF-8");
                type = "application/json";
            } else {
                String name = path.equals("/") ? "index.html" : path.replaceAll(".*/", "");
                Path f = Paths.get(a[1], name);
                out = Files.exists(f) ? Files.readAllBytes(f) : new byte[0];
                if (name.endsWith(".js")) type = "text/javascript"; else if (name.endsWith(".css")) type = "text/css";
            }
            x.getResponseHeaders().set("Content-Type", type + "; charset=utf-8");
            x.getResponseHeaders().set("Cache-Control", "no-store");
            x.sendResponseHeaders(200, out.length == 0 ? -1 : out.length);
            if (out.length > 0) x.getResponseBody().write(out);
            x.close();
        });
        s.setExecutor(Executors.newCachedThreadPool());
        s.start();
        System.out.println("ready");
    }
}
