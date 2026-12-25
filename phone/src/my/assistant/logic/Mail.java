package my.assistant.logic;

import static java.nio.charset.StandardCharsets.ISO_8859_1;
import static java.nio.charset.StandardCharsets.UTF_8;
import static my.assistant.logic.Json.*;

import java.io.*;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.Charset;
import java.nio.charset.CodingErrorAction;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/** Read customer emails from Gmail, and save replies as drafts. Nothing here can send, delete or mark an email. */
public final class Mail {
    private Mail() {}

    public interface Dialer { Socket open() throws IOException; }
    /** Tests point this at a pretend Gmail. */
    public static Dialer dialer = Mail::gmail;
    /** Tests can fix the time zone. */
    public static ZoneId zone;

    static final int MOST = 40, PIECE = 200_000;
    private static final String OFFLINE = "Gmail could not be reached. Check the internet connection.";
    private static final Pattern LITERAL = Pattern.compile("\\{(\\d{1,9})\\}$"), NUMBER = Pattern.compile("UID (\\d+)"),
            WORD = Pattern.compile("=\\?([^?\\s]+)\\?([bBqQ])\\?([^?\\s]*)\\?="),
            ODD = Pattern.compile("[\\x00-\\x08\\x0b-\\x1f\\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]"),
            GAPS = Pattern.compile("[^\\S\\n]+", Pattern.UNICODE_CHARACTER_CLASS),
            BLANKS = Pattern.compile("\\n\\s*\\n\\s*(?:\\n\\s*)*", Pattern.UNICODE_CHARACTER_CLASS),
            EDGES = Pattern.compile("^\\s+|\\s+$", Pattern.UNICODE_CHARACTER_CLASS),
            SPACE = Pattern.compile("\\s+", Pattern.UNICODE_CHARACTER_CLASS);

    static final class Refused extends Exception { Refused(String m) { super(m); } }

    public static final class Loaded {
        public final List<Map<String, Object>> mails = new ArrayList<>();
        public String box = "";
        public long newest;
    }

    private static ZoneId zone() { return zone == null ? ZoneId.systemDefault() : zone; }

    private static Socket gmail() throws IOException {
        SSLSocket s = (SSLSocket) SSLSocketFactory.getDefault().createSocket();
        try {
            s.connect(new InetSocketAddress("imap.gmail.com", 993), 15000);
            s.setSoTimeout(25000);
            SSLParameters p = s.getSSLParameters();
            p.setEndpointIdentificationAlgorithm("HTTPS");  // be sure the other end really is Gmail
            s.setSSLParameters(p);
            s.startHandshake();
            return s;
        } catch (IOException | RuntimeException e) {
            try { s.close(); } catch (IOException x) { /* already failing */ }
            throw e instanceof IOException ? (IOException) e : new IOException(e);
        }
    }

    // ---------- talking to Gmail ----------

    /** One line of an answer. The raw pieces that came with it are kept apart. */
    private static final class Line {
        String text;
        final List<byte[]> pieces = new ArrayList<>();
    }

    private static final class Box implements Closeable {
        final Socket socket;
        final InputStream in;
        final OutputStream out;
        int tag;

        Box() throws IOException {
            socket = dialer.open();
            try {
                in = new BufferedInputStream(socket.getInputStream());
                out = socket.getOutputStream();
                if (!read().text.startsWith("* OK")) throw new IOException("not ready");
            } catch (IOException e) {
                socket.close();
                throw e;
            }
        }

        Line read() throws IOException {
            Line line = new Line();
            StringBuilder all = new StringBuilder();
            while (true) {
                ByteArrayOutputStream raw = new ByteArrayOutputStream();
                for (int c; (c = in.read()) != '\n';) {
                    if (c < 0) throw new EOFException();
                    if (raw.size() > 1_000_000) throw new IOException("line too long");
                    raw.write(c);
                }
                String part = new String(raw.toByteArray(), ISO_8859_1);
                if (part.endsWith("\r")) part = part.substring(0, part.length() - 1);
                Matcher m = LITERAL.matcher(part);
                if (!m.find()) {
                    line.text = all.append(part).toString();
                    return line;
                }
                int size = Integer.parseInt(m.group(1));
                if (size > 5_000_000) throw new IOException("too large");
                byte[] piece = new byte[size];
                for (int got = 0, n; got < size; got += n) if ((n = in.read(piece, got, size - got)) < 0) throw new EOFException();
                line.pieces.add(piece);
                all.append(part, 0, m.start()).append('\u0000');
            }
        }

        private void send(String text) throws IOException {
            out.write((text + "\r\n").getBytes(UTF_8));
            out.flush();
        }

        private List<Line> until(String t) throws IOException, Refused {
            List<Line> lines = new ArrayList<>();
            while (true) {
                Line l = read();
                if (!l.text.startsWith(t + " ")) { lines.add(l); continue; }
                if (!l.text.startsWith(t + " OK")) throw new Refused(l.text);
                return lines;
            }
        }

        /** Send a command and return what came before its OK. */
        List<Line> ask(String command) throws IOException, Refused {
            String t = "A" + ++tag;
            send(t + " " + command);
            return until(t);
        }

        void append(String folder, byte[] raw) throws IOException, Refused {
            String t = "A" + ++tag;
            send(t + " APPEND " + quoted(folder) + " (\\Draft \\Seen) {" + raw.length + "}");
            Line l = read();
            while (l.text.startsWith("* ")) l = read();
            if (!l.text.startsWith("+")) throw new Refused(l.text);
            out.write(raw);
            send("");
            until(t);
        }

        @Override public void close() {
            try { send("A" + ++tag + " LOGOUT"); } catch (IOException e) { /* closing anyway */ }
            try { socket.close(); } catch (IOException e) { /* closing anyway */ }
        }
    }

    private static String quoted(String name) throws Refused {
        if (!name.matches("[\\x20-\\x7e]*")) throw new Refused("not plain letters");
        return '"' + name.replace("\\", "\\\\").replace("\"", "\\\"") + '"';
    }

    private static Box connect(String address, String secret) throws Shops.Problem {
        Box box;
        try {
            box = new Box();
        } catch (IOException e) {
            throw new Shops.Problem(OFFLINE);
        }
        try {
            box.ask("LOGIN " + quoted(address) + " " + quoted(secret));
            return box;
        } catch (Refused e) {
            box.close();
            throw new Shops.Problem("Gmail did not accept the app password for " + address + ".");
        } catch (IOException e) {
            box.close();
            throw new Shops.Problem(OFFLINE);
        }
    }

    private static List<Long> found(List<Line> lines) {
        List<Long> numbers = new ArrayList<>();
        for (Line l : lines) if (l.text.startsWith("* SEARCH"))
            for (String n : l.text.substring(8).trim().split(" ")) if (n.matches("\\d+")) numbers.add(Long.parseLong(n));
        Collections.sort(numbers);
        return numbers;
    }

    /** The recent emails, newest first. They stay unread. */
    public static Loaded load(String address, String secret, String label) throws Shops.Problem {
        boolean all = label == null || label.isEmpty();
        try (Box box = connect(address, secret)) {
            List<Line> lines;
            try {
                lines = box.ask("EXAMINE " + quoted(all ? "INBOX" : label));
            } catch (Refused e) {
                throw new Shops.Problem("There is no label called \"" + label + "\" in " + address + ".");
            }
            Loaded out = new Loaded();
            for (Line l : lines) {
                Matcher m = Pattern.compile("UIDVALIDITY (\\d+)").matcher(l.text);
                if (m.find()) out.box = m.group(1);
            }
            List<Long> numbers;
            try {
                numbers = found(box.ask("UID SEARCH X-GM-RAW " + quoted(all ? "newer_than:30d -category:promotions -category:social" : "newer_than:60d")));
            } catch (Refused e) {  // not Gmail's own search
                numbers = found(box.ask("UID SEARCH SINCE " + DateTimeFormatter.ofPattern("d-MMM-yyyy", Locale.US).format(LocalDate.now(zone()).minusDays(30))));
            }
            if (numbers.isEmpty()) return out;
            out.newest = numbers.get(numbers.size() - 1);
            StringBuilder set = new StringBuilder();
            for (Long n : numbers.subList(Math.max(0, numbers.size() - MOST), numbers.size())) set.append(set.length() == 0 ? "" : ",").append(n);
            for (Line l : box.ask("UID FETCH " + set + " (UID FLAGS BODY.PEEK[]<0." + PIECE + ">)")) {
                Map<String, Object> one = l.pieces.isEmpty() ? null : understand(l.text, l.pieces.get(0), address);
                if (one != null) out.mails.add(one);
            }
            out.mails.sort((a, b) -> str(b, "when").compareTo(str(a, "when")));
            return out;
        } catch (Refused | IOException e) {
            throw new Shops.Problem("Reading " + address + " did not work. It will be tried again later.");
        }
    }

    /** Put a reply in the account's Drafts, for the person to check and send. */
    public static void saveDraft(String address, String secret, Map<String, Object> mail, String text) throws Shops.Problem {
        byte[] raw = compose(mail, text);
        try (Box box = connect(address, secret)) {
            String folder = "[Gmail]/Drafts";
            for (Line l : box.ask("LIST \"\" \"*\"")) {  // it has another name when Gmail is not in English
                Matcher m = Pattern.compile("^\\* LIST \\(([^)]*)\\) (?:\"(?:[^\"\\\\]|\\\\.)*\"|NIL) (.+)$").matcher(l.text);
                if (!m.find() || !m.group(1).contains("\\Drafts")) continue;
                String name = m.group(2).trim();
                if (name.equals("\u0000") && !l.pieces.isEmpty()) name = new String(l.pieces.get(0), ISO_8859_1);
                else if (name.startsWith("\"") && name.endsWith("\"") && name.length() > 1) name = name.substring(1, name.length() - 1).replaceAll("\\\\(.)", "$1");
                folder = name;
            }
            box.append(folder, raw);
        } catch (Refused | IOException e) {
            throw new Shops.Problem("Gmail did not save the draft. Try again.");
        }
    }

    // ---------- reading one email ----------

    static String clean(String text) {
        String t = ODD.matcher(text.replace("\r\n", "\n").replace('\u00a0', ' ')).replaceAll("");
        t = BLANKS.matcher(GAPS.matcher(t).replaceAll(" ")).replaceAll("\n\n");
        return EDGES.matcher(t).replaceAll("");
    }

    /** On one line, so nothing in it can start a new header. */
    static String line(String value) {
        return SPACE.matcher(clean(value == null ? "" : value)).replaceAll(" ");
    }

    private static String decode(byte[] raw, String charset) {
        if (charset != null && !charset.isEmpty()) try {
            return new String(raw, Charset.forName(charset.trim()));
        } catch (RuntimeException e) {
            // an unknown name: work it out below
        }
        try {
            return UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(raw)).toString();
        } catch (CharacterCodingException e) {
            return new String(raw, Charset.isSupported("windows-1252") ? Charset.forName("windows-1252") : ISO_8859_1);
        }
    }

    private static byte[] base64(String text) {
        String s = text.replaceAll("[^A-Za-z0-9+/]", "");
        if (s.length() % 4 == 1) s = s.substring(0, s.length() - 1);  // cut short
        try { return Base64.getDecoder().decode(s); } catch (IllegalArgumentException e) { return new byte[0]; }
    }

    private static byte[] quotedPrintable(byte[] in, boolean header) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (int i = 0; i < in.length; i++) {
            int c = in[i];
            if (c == '_' && header) out.write(' ');
            else if (c != '=') out.write(c);
            else if (i + 1 < in.length && in[i + 1] == '\n') i++;
            else if (i + 2 < in.length && in[i + 1] == '\r' && in[i + 2] == '\n') i += 2;
            else if (i + 2 < in.length && Character.digit(in[i + 1], 16) >= 0 && Character.digit(in[i + 2], 16) >= 0) {
                out.write(Character.digit(in[i + 1], 16) * 16 + Character.digit(in[i + 2], 16));
                i += 2;
            } else out.write(c);
        }
        return out.toByteArray();
    }

    /** Turn =?utf-8?B?...?= words in a header into letters. */
    static String unword(String header) {
        Matcher m = WORD.matcher(header.replaceAll("(\\?=)\\s+(?==\\?)", "$1"));
        StringBuffer out = new StringBuffer();
        while (m.find()) {
            byte[] raw = m.group(2).equalsIgnoreCase("b") ? base64(m.group(3)) : quotedPrintable(m.group(3).getBytes(ISO_8859_1), true);
            m.appendReplacement(out, Matcher.quoteReplacement(decode(raw, m.group(1).split("\\*")[0])));
        }
        return m.appendTail(out).toString();
    }

    /** {name, address} from a From or Reply-To line. */
    static String[] person(String header) {
        String v = header.replaceAll("\\s+", " ").trim(), name = "", address;
        Matcher angle = Pattern.compile("<([^<>\\s]*)>").matcher(v);
        if (angle.find()) {
            address = angle.group(1);
            name = v.substring(0, angle.start()).trim();
        } else {
            Matcher note = Pattern.compile("\\(([^()]*)\\)").matcher(v);
            if (note.find()) {
                name = note.group(1);
                v = note.replaceAll(" ");
            }
            address = v.trim().split("[ ,;]")[0];
        }
        if (name.length() > 1 && name.startsWith("\"") && name.endsWith("\"")) name = name.substring(1, name.length() - 1).replaceAll("\\\\(.)", "$1");
        return new String[]{line(unword(name)), line(address)};
    }

    static LocalDateTime when(String header) {
        try {
            String v = header.replaceAll("\\([^)]*\\)", " ").replaceAll("\\s+", " ").trim().replaceFirst(" (UT|UTC|Z)$", " GMT");
            return ZonedDateTime.parse(v, DateTimeFormatter.RFC_1123_DATE_TIME).withZoneSameInstant(zone()).toLocalDateTime().withNano(0);
        } catch (RuntimeException e) {
            return LocalDateTime.now(zone()).withNano(0);
        }
    }

    /** One part of an email: its header lines and what follows them. */
    static final class Part {
        private final Map<String, String> heads = new HashMap<>();
        private final byte[] body;

        Part(byte[] raw) {
            int end = raw.length, start = raw.length;
            if (raw.length > 0 && (raw[0] == '\n' || raw[0] == '\r')) {  // no header lines at all
                end = 0;
                start = raw[0] == '\n' ? 1 : 2;
            } else for (int i = 0; i < raw.length; i++) {
                if (raw[i] != '\n') continue;
                int blank = i + 1 < raw.length && raw[i + 1] == '\n' ? 2 : i + 2 < raw.length && raw[i + 1] == '\r' && raw[i + 2] == '\n' ? 3 : 0;
                if (blank > 0) {
                    end = i;
                    start = i + blank;
                    break;
                }
            }
            String name = null;
            StringBuilder value = new StringBuilder();
            for (String l : decode(Arrays.copyOfRange(raw, 0, end), null).split("\r?\n")) {
                if (name != null && (l.startsWith(" ") || l.startsWith("\t"))) {
                    value.append(' ').append(l.trim());
                    continue;
                }
                if (name != null) heads.putIfAbsent(name, value.toString());
                int colon = l.indexOf(':');
                name = colon <= 0 ? null : l.substring(0, colon).trim().toLowerCase(Locale.ROOT);
                value = new StringBuilder(colon <= 0 ? "" : l.substring(colon + 1).trim());
            }
            if (name != null) heads.putIfAbsent(name, value.toString());
            body = Arrays.copyOfRange(raw, Math.min(start, raw.length), raw.length);
        }

        String head(String name) { return heads.getOrDefault(name, ""); }

        String type() {
            String t = head("content-type").split(";")[0].trim().toLowerCase(Locale.ROOT);
            return t.isEmpty() ? "text/plain" : t;
        }

        String param(String header, String name) {
            Matcher m = Pattern.compile("(?i);\\s*" + name + "(\\*?)\\s*=\\s*(?:\"((?:[^\"\\\\]|\\\\.)*)\"|([^;\\s]*))").matcher(";" + head(header));
            if (!m.find()) return "";
            String v = m.group(2) != null ? m.group(2).replaceAll("\\\\(.)", "$1") : m.group(3);
            if (!m.group(1).isEmpty() && v.matches("[^']*'[^']*'.*")) try {  // name*=utf-8''caf%C3%A9.pdf
                String[] p = v.split("'", 3);
                return URLDecoder.decode(p[2].replace("+", "%2B"), p[0].isEmpty() ? "UTF-8" : p[0]);
            } catch (UnsupportedEncodingException | RuntimeException e) {
                return v;
            }
            return unword(v);
        }

        boolean attached() { return head("content-disposition").trim().toLowerCase(Locale.ROOT).startsWith("attachment"); }

        String fileName() {
            String n = param("content-disposition", "filename");
            return n.isEmpty() ? param("content-type", "name") : n;
        }

        String text() {
            String how = head("content-transfer-encoding").trim().toLowerCase(Locale.ROOT);
            byte[] raw = how.equals("base64") ? base64(new String(body, ISO_8859_1)) : how.equals("quoted-printable") ? quotedPrintable(body, false) : body;
            return decode(raw, param("content-type", "charset"));
        }

        List<Part> parts() {
            List<Part> out = new ArrayList<>();
            String mark = "--" + param("content-type", "boundary"), all = new String(body, ISO_8859_1);
            if (!type().startsWith("multipart/") || mark.length() == 2) return out;
            int from = -1;  // where the current part starts, once inside the first marker
            for (int at = 0; at <= all.length();) {
                int next = all.indexOf('\n', at), stop = next < 0 ? all.length() : next;
                String l = all.substring(at, stop);
                if (l.endsWith("\r")) l = l.substring(0, l.length() - 1);
                boolean last = l.startsWith(mark + "--");
                if (l.startsWith(mark) && l.substring(last ? mark.length() + 2 : mark.length()).trim().isEmpty()) {
                    if (from >= 0) out.add(new Part(Arrays.copyOfRange(body, from, Math.max(from, at - (at >= 2 && all.charAt(at - 2) == '\r' ? 2 : 1)))));
                    from = last ? -1 : Math.min(stop + 1, all.length());
                    if (last) break;
                }
                if (next < 0) break;
                at = next + 1;
            }
            if (from >= 0 && from < all.length()) out.add(new Part(Arrays.copyOfRange(body, from, body.length)));  // cut short before its end
            return out;
        }

        /** The first part of this kind that is not an attached file. */
        Part find(String kind, int depth) {
            if (!type().startsWith("multipart/")) return type().equals(kind) && !attached() ? this : null;
            if (depth < 8) for (Part p : parts()) {
                Part found = p.find(kind, depth + 1);
                if (found != null) return found;
            }
            return null;
        }

        void files(List<Object> names, int depth) {
            if (type().startsWith("multipart/")) {
                if (depth < 8) for (Part p : parts()) p.files(names, depth + 1);
            } else if (attached() || !fileName().isEmpty()) {
                String n = line(fileName());
                names.add(n.isEmpty() ? "a file" : n);
            }
        }
    }

    private static final Map<String, String> NAMED = new HashMap<>();
    static {
        String[] pairs = {"amp", "&", "lt", "<", "gt", ">", "quot", "\"", "apos", "'", "nbsp", " ", "mdash", "\u2014", "ndash", "\u2013", "rsquo", "\u2019",
                "lsquo", "\u2018", "rdquo", "\u201d", "ldquo", "\u201c", "hellip", "\u2026", "copy", "\u00a9", "reg", "\u00ae", "trade", "\u2122", "bull", "\u2022",
                "middot", "\u00b7", "euro", "\u20ac", "pound", "\u00a3", "deg", "\u00b0", "frac12", "\u00bd", "eacute", "\u00e9", "zwnj", ""};
        for (int i = 0; i < pairs.length; i += 2) NAMED.put(pairs[i], pairs[i + 1]);
    }

    /** The readable words of an HTML email. */
    static String words(String html) {
        String t = html.replaceAll("(?is)<!--.*?-->", "").replaceAll("(?is)<(style|script|head|title)\\b.*?</\\1\\s*>", "")
                .replaceAll("(?is)<(style|script)\\b.*", "").replaceAll("\\s+", " ")
                .replaceAll("(?i)<(br|p|div|tr|li|h1|h2|h3|table)\\b[^>]*>", "\n").replaceAll("<[^>]*>", "");
        Matcher m = Pattern.compile("&(#[xX]?[0-9a-fA-F]{1,7}|[a-zA-Z][a-zA-Z0-9]{1,10});").matcher(t);
        StringBuffer out = new StringBuffer();
        while (m.find()) {
            String e = m.group(1), to = null;
            try {
                if (e.startsWith("#")) {
                    int code = e.charAt(1) == 'x' || e.charAt(1) == 'X' ? Integer.parseInt(e.substring(2), 16) : Integer.parseInt(e.substring(1));
                    if (Character.isValidCodePoint(code) && code > 0) to = new String(Character.toChars(code));
                } else to = NAMED.get(e);
            } catch (NumberFormatException x) {
                // leave it as written
            }
            m.appendReplacement(out, Matcher.quoteReplacement(to == null ? m.group() : to));
        }
        return m.appendTail(out).toString();
    }

    /** What the screens need from one raw email, or null for the person's own and unreadable ones. */
    static Map<String, Object> understand(String facts, byte[] raw, String own) {
        try {
            Matcher number = NUMBER.matcher(facts);
            if (!number.find()) return null;
            long uid = Long.parseLong(number.group(1));
            Part m = new Part(raw);
            String[] from = person(m.head("from")), back = person(m.head("reply-to"));
            String address = from[1];
            if (!address.contains("@") || address.equalsIgnoreCase(own)) return null;
            Part body = m.find("text/plain", 0);
            if (body == null) body = m.find("text/html", 0);
            String text = body == null ? "" : body.text();
            text = clean(body != null && body.type().equals("text/html") ? words(text) : text);
            if (text.length() > 30000) text = text.substring(0, 30000);
            List<Object> files = new ArrayList<>();
            m.files(files, 0);
            String subject = line(unword(m.head("subject")));
            return map("key", own + "|" + uid, "account", own, "uid", (double) uid, "seen", facts.contains("\\Seen"),
                    "name", from[0].isEmpty() ? address : from[0], "address", address, "reply_to", back[1].isEmpty() ? address : back[1],
                    "subject", subject.isEmpty() ? "(no subject)" : subject, "when", when(m.head("date")).toString(),
                    "text", text.isEmpty() ? "(This email has no text.)" : text, "files", files,
                    "id", line(m.head("message-id")), "references", line(m.head("references")));
        } catch (RuntimeException e) {  // one odd email must not hide the others
            return null;
        }
    }

    // ---------- writing a draft ----------

    private static boolean plain(String s) { return s.matches("[\\x20-\\x7e]*"); }

    /** Letters outside plain English are packed the way email headers need. */
    private static String packed(String text) {
        if (plain(text)) return text;
        List<String> words = new ArrayList<>();
        for (int i = 0; i < text.length();) {
            int end = Math.min(text.length(), text.offsetByCodePoints(i, Math.min(10, text.codePointCount(i, text.length()))));
            words.add("=?utf-8?B?" + Base64.getEncoder().encodeToString(text.substring(i, end).getBytes(UTF_8)) + "?=");
            i = end;
        }
        return String.join("\r\n ", words);
    }

    static byte[] compose(Map<String, Object> mail, String text) throws Shops.Problem {
        String to = str(mail, "reply_to"), account = str(mail, "account"), name = to.equals(str(mail, "address")) ? line(str(mail, "name")) : "";
        if (!to.matches("[\\x21-\\x7e&&[^<>,;:\"()\\[\\]\\\\@]]+@[\\x21-\\x7e&&[^<>,;:\"()\\[\\]\\\\@]]+"))
            throw new Shops.Problem("The customer's address does not look right, so the draft was not saved. Reply in Gmail instead.");
        if (name.length() > 100) name = name.substring(0, 100);
        String who = name.isEmpty() || name.equals(to) ? to
                : (!plain(name) ? packed(name) : name.matches("[A-Za-z0-9 !#$%&'*+/=?^_`{|}~-]+") ? name : '"' + name.replace("\\", "\\\\").replace("\"", "\\\"") + '"') + " <" + to + ">";
        String subject = line(str(mail, "subject"));
        if (!subject.matches("(?i)re:.*")) subject = "Re: " + subject;
        if (subject.length() > 250) subject = subject.substring(0, 250);
        String id = line(str(mail, "id")).replaceAll("[^\\x21-\\x7e]", "");
        StringBuilder b = new StringBuilder();
        b.append("To: ").append(who).append("\r\nFrom: ").append(account).append("\r\nSubject: ").append(packed(subject))
                .append("\r\nDate: ").append(DateTimeFormatter.RFC_1123_DATE_TIME.format(ZonedDateTime.now(zone()).withNano(0)))
                .append("\r\nMessage-ID: <").append(UUID.randomUUID()).append('@').append(account.substring(account.indexOf('@') + 1)).append(">\r\n");
        if (!id.isEmpty()) {
            List<String> chain = new ArrayList<>();
            for (String r : line(str(mail, "references")).split(" ")) if (r.matches("<[\\x21-\\x7e&&[^<>]]+>")) chain.add(r);
            if (id.matches("<[^<>]+>")) chain.add(id);
            b.append("In-Reply-To: ").append(id).append("\r\n");
            if (!chain.isEmpty()) b.append("References: ").append(String.join("\r\n ", chain.subList(Math.max(0, chain.size() - 10), chain.size()))).append("\r\n");
        }
        b.append("MIME-Version: 1.0\r\nContent-Type: text/plain; charset=\"utf-8\"\r\nContent-Transfer-Encoding: base64\r\n\r\n")
                .append(Base64.getMimeEncoder(76, new byte[]{'\r', '\n'}).encodeToString((EDGES.matcher(text).replaceAll("").replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n").getBytes(UTF_8)))
                .append("\r\n");
        return b.toString().getBytes(ISO_8859_1);
    }
}
