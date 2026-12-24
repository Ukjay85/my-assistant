package my.assistant.logic;

import java.io.*;
import java.net.*;
import java.util.*;
import java.util.regex.*;

/** Fetches pages and reads the few things we need out of them. */
public final class Web {
    private Web() {}

    /** The site answered, but refused or had no such page. */
    public static class Refused extends IOException {
        public final int code;
        public Refused(int code) { super("error " + code); this.code = code; }
    }

    public static class Page {
        public final String text, url;
        public Page(String text, String url) { this.text = text; this.url = url; }
    }

    /** Swapped by the tests. */
    public interface Fetcher { Page get(String url, int seconds) throws IOException; }
    public static Fetcher fetcher = Web::download;

    public static Page fetch(String url) throws IOException { return fetcher.get(url, 12); }

    static Page download(String url, int seconds) throws IOException {
        if (!url.startsWith("https://") && !url.startsWith("http://")) throw new IOException("not a web address");
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(seconds * 1000);
        c.setReadTimeout(seconds * 1000);
        c.setRequestProperty("User-Agent", "DailyItemFinder/1.0");
        try {
            int code = c.getResponseCode();
            if (code != 200) throw new Refused(code);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] part = new byte[16384];
            try (InputStream in = c.getInputStream()) {
                int n;
                while (out.size() < 4_000_000 && (n = in.read(part)) > 0) out.write(part, 0, n);
            }
            Matcher m = Pattern.compile("charset=\"?([\\w-]+)").matcher(String.valueOf(c.getContentType()));
            String set = m.find() ? m.group(1) : "UTF-8", text;
            try { text = out.toString(set); } catch (UnsupportedEncodingException e) { text = out.toString("UTF-8"); }
            return new Page(text, c.getURL().toString());
        } finally {
            c.disconnect();
        }
    }

    public static String encode(String s) {
        try { return URLEncoder.encode(s, "UTF-8"); } catch (UnsupportedEncodingException e) { throw new IllegalStateException(e); }
    }

    /** The full address of a link found on a page, without its #part, or null. */
    public static String join(String base, String link) {
        try { return new URL(new URL(base), link.trim()).toString().split("#")[0]; }
        catch (MalformedURLException e) { return null; }
    }

    // ----- reading HTML -----

    /** Called for each piece of a page, in order. */
    public interface Reader {
        void start(String tag, Map<String, String> attrs);
        void text(String text);
        void end(String tag);
    }

    private static final Pattern ATTR = Pattern.compile("([^\\s=/>\"']+)(?:\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)'|([^\\s>]*)))?");

    public static void read(String s, Reader r) {
        int i = 0, n = s.length();
        while (i < n) {
            int lt = s.indexOf('<', i);
            if (lt < 0) lt = n;
            if (lt > i) r.text(plain(s.substring(i, lt)));
            if (lt >= n) return;
            if (s.startsWith("<!--", lt)) {
                int e = s.indexOf("-->", lt + 4);
                i = e < 0 ? n : e + 3;
                continue;
            }
            char c = lt + 1 < n ? s.charAt(lt + 1) : ' ';
            if (!Character.isLetter(c) && c != '/' && c != '!' && c != '?') { r.text("<"); i = lt + 1; continue; }
            int e = lt + 1;  // find the end of the tag, skipping any > inside quotes
            char quote = 0;
            for (; e < n; e++) {
                char d = s.charAt(e);
                if (quote != 0) { if (d == quote) quote = 0; }
                else if ((d == '"' || d == '\'') && s.charAt(e - 1) == '=') quote = d;
                else if (d == '>') break;
            }
            if (e >= n) return;
            String inside = s.substring(lt + 1, e);
            i = e + 1;
            if (c == '!' || c == '?') continue;
            boolean closing = c == '/';
            Matcher name = Pattern.compile("[A-Za-z][^\\s/>]*").matcher(inside);
            if (!name.find()) continue;
            String tag = name.group().toLowerCase(Locale.ROOT);
            if (closing) { r.end(tag); continue; }
            Map<String, String> attrs = new HashMap<>();
            Matcher a = ATTR.matcher(inside);
            a.region(name.end(), inside.length());
            while (a.find()) {
                String v = a.group(2) != null ? a.group(2) : a.group(3) != null ? a.group(3) : a.group(4);
                String k = a.group(1).toLowerCase(Locale.ROOT);
                if (!attrs.containsKey(k)) attrs.put(k, v == null ? "" : plain(v));
            }
            r.start(tag, attrs);
            if (tag.equals("script") || tag.equals("style")) {  // its contents are not HTML
                Matcher end = Pattern.compile("</" + tag, Pattern.CASE_INSENSITIVE).matcher(s);
                int stop = end.find(i) ? end.start() : n;
                if (stop > i) r.text(s.substring(i, stop));
                i = stop;
            }
        }
    }

    private static final Pattern CODE = Pattern.compile("&(#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,8});");
    private static final Map<String, String> NAMES = new HashMap<>();
    static {
        String[] t = ("amp & lt < gt > quot \" apos ' ndash \u2013 mdash \u2014 hellip \u2026 lsquo \u2018 rsquo \u2019 "
                + "ldquo \u201c rdquo \u201d reg \u00ae trade \u2122 copy \u00a9 deg \u00b0 frac12 \u00bd frac14 \u00bc frac34 \u00be "
                + "times \u00d7 eacute \u00e9 prime \u2032 Prime \u2033 bull \u2022 middot \u00b7 dollar $ cent \u00a2 pound \u00a3 "
                + "euro \u20ac ntilde \u00f1 egrave \u00e8 ouml \u00f6 uuml \u00fc auml \u00e4 num #").split(" ");
        for (int i = 0; i + 1 < t.length; i += 2) NAMES.put(t[i], t[i + 1]);
        NAMES.put("nbsp", "\u00a0");
    }

    /** Turn &amp;amp; and friends into the characters they stand for. */
    public static String plain(String s) {
        if (s.indexOf('&') < 0) return s;
        Matcher m = CODE.matcher(s);
        StringBuffer b = new StringBuffer();
        while (m.find()) {
            String k = m.group(1), v = NAMES.get(k);
            if (k.charAt(0) == '#') {
                boolean hex = k.charAt(1) == 'x' || k.charAt(1) == 'X';
                int code = Integer.parseInt(k.substring(hex ? 2 : 1), hex ? 16 : 10);
                v = Character.isValidCodePoint(code) ? new String(Character.toChars(code)) : "";
            }
            m.appendReplacement(b, Matcher.quoteReplacement(v == null ? m.group() : v));
        }
        return m.appendTail(b).toString();
    }

    public static String tidy(String s) { return s.replaceAll("[\\s\u00a0]+", " ").trim(); }

    /** Every link on a page with its text: {address, text}. */
    public static List<String[]> links(String html) {
        List<String[]> out = new ArrayList<>();
        read(html, new Reader() {
            String href; StringBuilder words = new StringBuilder(); boolean code;
            public void start(String tag, Map<String, String> a) {
                code = tag.equals("script") || tag.equals("style");
                if (tag.equals("a") && a.get("href") != null && !a.get("href").isEmpty()) { href = a.get("href"); words.setLength(0); }
                else if (tag.equals("img") && href != null && a.get("alt") != null) words.append(' ').append(a.get("alt"));
            }
            public void text(String t) { if (href != null && !code) words.append(' ').append(t); }
            public void end(String tag) {
                code = false;
                if (tag.equals("a") && href != null) { out.add(new String[]{href, tidy(words.toString())}); href = null; }
            }
        });
        return out;
    }
}
