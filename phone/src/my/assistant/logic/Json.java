package my.assistant.logic;

import java.util.*;

/** Reads and writes JSON as plain maps, lists, strings, numbers (Double), booleans and nulls. */
public final class Json {
    private final String s;
    private int i;

    private Json(String s) { this.s = s; }

    public static Object parse(String text) {
        Json j = new Json(text);
        Object v = j.value(0);
        j.space();
        if (j.i < j.s.length()) throw j.bad();
        return v;
    }

    private IllegalArgumentException bad() { return new IllegalArgumentException("not valid JSON at " + i); }

    private void space() { while (i < s.length() && (Character.isWhitespace(s.charAt(i)) || s.charAt(i) == '\uFEFF')) i++; }

    private char peek() { if (i >= s.length()) throw bad(); return s.charAt(i); }

    private Object value(int depth) {
        if (depth > 200) throw bad();
        space();
        char c = peek();
        if (c == '{') {
            Map<String, Object> m = new LinkedHashMap<>();
            i++; space();
            if (peek() == '}') { i++; return m; }
            while (true) {
                space();
                if (peek() != '"') throw bad();
                String k = string();
                space();
                if (peek() != ':') throw bad();
                i++;
                m.put(k, value(depth + 1));
                space();
                char d = peek(); i++;
                if (d == '}') return m;
                if (d != ',') throw bad();
            }
        }
        if (c == '[') {
            List<Object> l = new ArrayList<>();
            i++; space();
            if (peek() == ']') { i++; return l; }
            while (true) {
                l.add(value(depth + 1));
                space();
                char d = peek(); i++;
                if (d == ']') return l;
                if (d != ',') throw bad();
            }
        }
        if (c == '"') return string();
        if (s.startsWith("true", i)) { i += 4; return true; }
        if (s.startsWith("false", i)) { i += 5; return false; }
        if (s.startsWith("null", i)) { i += 4; return null; }
        int from = i;
        while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) i++;
        if (from == i) throw bad();
        return Double.valueOf(s.substring(from, i));
    }

    private String string() {
        StringBuilder b = new StringBuilder();
        i++;
        while (true) {
            char c = peek(); i++;
            if (c == '"') return b.toString();
            if (c != '\\') { b.append(c); continue; }
            c = peek(); i++;
            switch (c) {
                case 'n': b.append('\n'); break;
                case 't': b.append('\t'); break;
                case 'r': b.append('\r'); break;
                case 'b': b.append('\b'); break;
                case 'f': b.append('\f'); break;
                case 'u':
                    if (i + 4 > s.length()) throw bad();
                    b.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                    i += 4;
                    break;
                default: b.append(c);
            }
        }
    }

    public static String write(Object v) {
        StringBuilder b = new StringBuilder();
        write(v, b);
        return b.toString();
    }

    private static void write(Object v, StringBuilder b) {
        if (v == null || v instanceof Boolean) b.append(v);
        else if (v instanceof Number) {
            double d = ((Number) v).doubleValue();
            if (d == Math.rint(d) && Math.abs(d) < 1e15) b.append((long) d);
            else if (Double.isNaN(d) || Double.isInfinite(d)) b.append("null");
            else b.append(d);
        } else if (v instanceof Map) {
            String gap = "{";
            for (Map.Entry<?, ?> e : ((Map<?, ?>) v).entrySet()) {
                b.append(gap); gap = ",";
                quote(e.getKey().toString(), b);
                b.append(':');
                write(e.getValue(), b);
            }
            b.append(gap.equals("{") ? "{}" : "}");
        } else if (v instanceof Iterable) {
            String gap = "[";
            for (Object o : (Iterable<?>) v) { b.append(gap); gap = ","; write(o, b); }
            b.append(gap.equals("[") ? "[]" : "]");
        } else quote(v.toString(), b);
    }

    private static void quote(String t, StringBuilder b) {
        b.append('"');
        for (int n = 0; n < t.length(); n++) {
            char c = t.charAt(n);
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c == '\n') b.append("\\n");
            else if (c < 32 || c == '\u2028' || c == '\u2029' || c == '<') b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        }
        b.append('"');
    }

    // ----- small helpers for the maps -----

    /** map("a", 1, "b", 2) */
    public static Map<String, Object> map(Object... pairs) {
        Map<String, Object> m = new LinkedHashMap<>();
        for (int n = 0; n < pairs.length; n += 2) m.put((String) pairs[n], pairs[n + 1]);
        return m;
    }

    public static String str(Map<String, Object> m, String k) { Object v = m.get(k); return v == null ? null : v.toString(); }

    public static Double num(Map<String, Object> m, String k) {
        Object v = m.get(k);
        return v instanceof Number ? (Double) ((Number) v).doubleValue() : null;
    }

    public static int whole(Map<String, Object> m, String k) { Double d = num(m, k); return d == null ? 0 : d.intValue(); }

    public static boolean yes(Map<String, Object> m, String k, boolean missing) {
        Object v = m.get(k);
        return v instanceof Boolean ? (Boolean) v : missing;
    }

    @SuppressWarnings("unchecked")
    public static Map<String, Object> obj(Object v) { return v instanceof Map ? (Map<String, Object>) v : new LinkedHashMap<>(); }

    @SuppressWarnings("unchecked")
    public static <T> List<T> list(Map<String, Object> m, String k) {
        Object v = m.get(k);
        if (v instanceof List) return (List<T>) v;
        List<T> fresh = new ArrayList<>();
        if (v == null) m.put(k, fresh);
        return fresh;
    }
}
