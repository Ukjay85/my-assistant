"""Check that the phone reads emails the same way the computer does.  Run: python parity_mail.py <folder of compiled test classes>"""
import base64
import glob
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
import mail  # noqa: E402

H = "From: \"Ann Lee\" <ann@example.com>\r\nTo: shop@gmail.com\r\nMessage-ID: <1@example.com>\r\nDate: Thu, 24 Dec 2026 10:00:00 -0500\r\n"
PDF = base64.encodebytes(b"%PDF-1.4 pretend" * 40).decode().replace("\n", "\r\n")
ALT = ("--b1\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nPlain words here.\r\n--b1\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>HTML words</p>\r\n--b1--\r\n")
SAMPLES = {
    "plain_qp": H + "Subject: =?utf-8?q?Caf=C3=A9_mold?=\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\nDo you ship to Canada? Caf=C3=A9=\r\n mold. 2 =3D 2\r\n",
    "html": H + "Subject: Hi\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<html><head><title>T</title><style>p{color:red}</style></head><body><!-- note --><div>Hello&nbsp;there</div>"
            "<p>Price &amp; time? &lt;soon&gt; &#8364;5 &#x41; &quot;q&quot;</p><ul><li>one<li>two</ul>line<br>break<br/>again<script>bad()</script><table><tr><td>a</td><td>b</td></tr></table></body></html>",
    "alternative": H + "Subject: Alt\r\nContent-Type: multipart/alternative; boundary=\"b1\"\r\n\r\npreamble\r\n" + ALT,
    "mixed": H + "Subject: With file\r\nContent-Type: multipart/mixed; boundary=outer\r\n\r\n--outer\r\nContent-Type: multipart/alternative; boundary=\"b1\"\r\n\r\n" + ALT
             + "\r\n--outer\r\nContent-Type: application/pdf; name=\"order form.pdf\"\r\nContent-Disposition: attachment; filename=\"order form.pdf\"\r\nContent-Transfer-Encoding: base64\r\n\r\n" + PDF + "--outer--\r\n",
    "base64": H + "Subject: =?UTF-8?B?" + base64.b64encode("Ünïcode ☕ subject".encode()).decode() + "?=\r\nContent-Type: text/plain; charset=\"UTF-8\"\r\nContent-Transfer-Encoding: base64\r\n\r\n"
              + base64.encodebytes("Hello ☕\n\nSecond paragraph — with a dash.\n".encode()).decode().replace("\n", "\r\n"),
    "latin1": H.replace("Ann Lee", "=?iso-8859-1?Q?Andr=E9_L=F3pez?=") + "Subject: Prix\r\nContent-Type: text/plain; charset=iso-8859-1\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\nCombien =E7a co=FBte?\r\n",
    "bare": "From: ann@example.com\r\n\r\nJust words.\r\n",
    "reply_to": H + "Reply-To: \"Orders Desk\" <desk@example.net>\r\nReferences: <a@x> <b@x>\r\nSubject: Re: order\r\n\r\nPlease reply to the desk.\r\n",
    "cut_short": H + "Subject: Cut\r\nContent-Type: multipart/mixed; boundary=outer\r\n\r\n--outer\r\nContent-Type: text/plain\r\n\r\nThe words came through.\r\n--outer\r\nContent-Type: application/pdf; name=big.pdf\r\n"
                 "Content-Disposition: attachment; filename=big.pdf\r\nContent-Transfer-Encoding: base64\r\n\r\n" + PDF[:300],
    "comment_name": "From: ann@example.com (Ann Lee)\r\nSubject: Old style\r\nDate: 24 Dec 2026 15:00:00 +0000\r\n\r\nHello.\r\n",
    "comma_name": H.replace("\"Ann Lee\"", "\"Lee, Ann\"") + "Subject: Comma\r\n\r\nHello.\r\n",
    "folded": H + "Subject: =?utf-8?B?" + base64.b64encode("A long subject ".encode()).decode() + "?=\r\n =?utf-8?B?" + base64.b64encode("split in two ☕".encode()).decode() + "?=\r\n\tand   folded\r\n\r\nBody.\r\n",
    "unix_lines": (H + "Subject: Unix\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nLine one\r\n\r\n\r\n\r\nLine two\u00a0with\u200b odd   spaces \t and tabs\r\n").replace("\r\n", "\n"),
    "related": H + "Subject: Picture\r\nContent-Type: multipart/related; boundary=rel\r\n\r\n--rel\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<div>See the picture</div><img src=\"cid:x\">\r\n--rel\r\n"
               "Content-Type: image/png; name=\"logo.png\"\r\nContent-Disposition: inline; filename=\"logo.png\"\r\nContent-ID: <x>\r\nContent-Transfer-Encoding: base64\r\n\r\n" + PDF[:120] + "\r\n--rel--\r\n",
    "empty": H + "Subject: Nothing\r\n\r\n",
    "own": "From: Me <SHOP@gmail.com>\r\nSubject: mine\r\n\r\nx\r\n",
    "no_sender": "Subject: who\r\n\r\nx\r\n",
    "star_name": H + "Subject: Star\r\nContent-Type: multipart/mixed; boundary=outer\r\n\r\n--outer\r\nContent-Type: text/plain\r\n\r\nSee file.\r\n--outer\r\nContent-Type: application/pdf\r\n"
                 "Content-Disposition: attachment; filename*=utf-8''caf%C3%A9%20menu.pdf\r\nContent-Transfer-Encoding: base64\r\n\r\n" + PDF[:120] + "\r\n--outer--\r\n",
}
FIELDS = ("name", "address", "reply_to", "subject", "text", "files", "id", "references", "seen", "uid", "when")


def main():
    with tempfile.TemporaryDirectory() as folder:
        for name, text in SAMPLES.items():
            with open(os.path.join(folder, name + ".eml"), "wb") as f:
                f.write(text.encode("utf-8") if name != "latin1" else text.encode("latin-1"))
        java = glob.glob(os.path.join(os.path.expanduser("~"), "android-tools", "jdk", "*", "bin", "java.exe"))[0]
        subprocess.run([java, "-cp", sys.argv[1], "my.assistant.logic.MailTest", folder], check=True)
        phone = {(m or {}).get("file", n): m for n, m in zip(sorted(n + ".eml" for n in SAMPLES), json.load(open(os.path.join(folder, "java.json"), encoding="utf-8")))}
        different = 0
        for name in sorted(SAMPLES):
            pc = mail.understand(b"UID 5 FLAGS ()", open(os.path.join(folder, name + ".eml"), "rb").read(), "shop@gmail.com")
            ph = phone[name + ".eml"]
            if pc is None or ph is None:
                if (pc is None) != (ph is None):
                    different += 1
                    print(name, "DIFFERENT: computer", pc is not None, "phone", ph is not None)
                continue
            pc["when"] = pc["when"].replace(microsecond=0).isoformat()[:16]
            ph["when"] = ph["when"][:16]
            for k in FIELDS:
                if (k, name) == ("name", "comment_name"):  # the phone also reads a name written the old way, in brackets
                    assert (pc[k], ph[k]) == ("ann@example.com", "Ann Lee"), (pc[k], ph[k])
                    continue
                if pc[k] != ph[k] and not (k == "when" and name in ("bare", "own")):  # no date given: each uses the time now
                    different += 1
                    print(name, k, "DIFFERENT\n  computer:", repr(pc[k]), "\n  phone:   ", repr(ph[k]))
        print(len(SAMPLES), "emails compared,", different, "different")
        return different


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
