package my.assistant.logic;

import static java.nio.charset.StandardCharsets.ISO_8859_1;

import java.io.*;
import java.net.*;
import java.util.*;

/** A pretend Gmail on this computer, for tests. It records anything that would change a mailbox. */
public class FakeGmail {
    public static class Msg {
        final long uid; final boolean seen; final byte[] raw;
        public Msg(long uid, boolean seen, String raw) { this.uid = uid; this.seen = seen; this.raw = raw.getBytes(ISO_8859_1); }
    }
    public final Map<String, List<Msg>> boxes = new LinkedHashMap<>();
    public final List<String> log = Collections.synchronizedList(new ArrayList<>());
    public volatile String password = "abcdefghijklmnop", savedIn, validity = "77";
    public volatile byte[] saved;
    public volatile boolean gmailSearch = true, down;
    private final ServerSocket server;

    public FakeGmail() throws IOException {
        server = new ServerSocket(0, 20, InetAddress.getLoopbackAddress());
        Thread t = new Thread(() -> { while (true) try { Socket s = server.accept(); new Thread(() -> serve(s)).start(); } catch (IOException e) { return; } });
        t.setDaemon(true);
        t.start();
        Mail.dialer = () -> {
            if (down) throw new IOException("no internet");
            Socket s = new Socket(InetAddress.getLoopbackAddress(), server.getLocalPort());
            s.setSoTimeout(5000);
            return s;
        };
    }

    private static String line(InputStream in) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        for (int c; (c = in.read()) != '\n';) { if (c < 0) throw new EOFException(); b.write(c); }
        return new String(b.toByteArray(), ISO_8859_1).replaceAll("\r$", "");
    }

    private void serve(Socket s) {
        try (Socket socket = s) {
            InputStream in = new BufferedInputStream(socket.getInputStream());
            OutputStream out = socket.getOutputStream();
            out.write("* OK Gimap ready\r\n".getBytes());
            List<Msg> box = null;
            while (true) {
                String l = line(in), tag = l.split(" ")[0], rest = l.substring(tag.length()).trim(), word = rest.split(" ")[0].toUpperCase();
                log.add(word.equals("LOGIN") ? "LOGIN" : rest);
                StringBuilder a = new StringBuilder();
                String end = "OK done";
                if (word.equals("LOGIN")) {
                    String[] q = rest.split("\"");
                    box = q.length > 3 && q[3].equals(password) ? boxes.get(q[1]) : null;
                    if (box == null) end = "NO [AUTHENTICATIONFAILED] Invalid credentials";
                } else if (word.equals("LOGOUT")) {
                    out.write(("* BYE\r\n" + tag + " OK bye\r\n").getBytes());
                    return;
                } else if (box == null) end = "BAD not signed in";
                else if (word.equals("EXAMINE")) {
                    if (rest.contains("\"INBOX\"") || rest.contains("\"Customers\"")) a.append("* ").append(box.size()).append(" EXISTS\r\n* OK [UIDVALIDITY ").append(validity).append("] UIDs valid\r\n");
                    else end = "NO [NONEXISTENT] Unknown Mailbox";
                } else if (rest.toUpperCase().startsWith("UID SEARCH")) {
                    if (rest.contains("X-GM-RAW") && !gmailSearch) end = "BAD Could not parse command";
                    else { a.append("* SEARCH"); for (Msg m : box) a.append(' ').append(m.uid); a.append("\r\n"); }
                } else if (rest.toUpperCase().startsWith("UID FETCH")) {
                    Set<String> want = new HashSet<>(Arrays.asList(rest.split(" ")[2].split(",")));
                    int n = 0;
                    for (Msg m : box) {
                        n++;
                        if (!want.contains("" + m.uid)) continue;
                        boolean flagsLast = m.uid % 2 == 0;  // Gmail may put these before or after the email itself
                        String facts = "UID " + m.uid + " FLAGS (" + (m.seen ? "\\Seen" : "") + ")";
                        out.write(("* " + n + " FETCH (" + (flagsLast ? "" : facts + " ") + "BODY[]<0> {" + m.raw.length + "}\r\n").getBytes());
                        out.write(m.raw);
                        out.write(((flagsLast ? " " + facts : "") + ")\r\n").getBytes());
                    }
                } else if (word.equals("LIST")) a.append("* LIST (\\HasNoChildren) \"/\" \"INBOX\"\r\n* LIST (\\Drafts \\HasNoChildren) \"/\" \"[Gmail]/Brouillons\"\r\n");
                else if (word.equals("APPEND")) {
                    int size = Integer.parseInt(rest.replaceAll(".*\\{(\\d+)\\}$", "$1"));
                    out.write("+ go ahead\r\n".getBytes());
                    byte[] raw = new byte[size];
                    for (int got = 0; got < size;) got += in.read(raw, got, size - got);
                    line(in);
                    saved = raw;
                    savedIn = rest.split("\"")[1] + " " + rest.replaceAll(".*(\\(.*\\)).*", "$1");
                } else end = "BAD unknown command";
                out.write((a + tag + " " + end + "\r\n").getBytes());
                out.flush();
            }
        } catch (IOException | RuntimeException e) {
            // the other end hung up
        }
    }
}
