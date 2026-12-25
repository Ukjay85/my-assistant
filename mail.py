"""Read customer emails from Gmail, and save replies as drafts. Nothing here can send, delete or mark an email."""
import base64
import ctypes
import email
import email.policy
import email.utils
import imaplib
import re
from ctypes import wintypes
from datetime import datetime, timedelta
from email.headerregistry import Address
from email.message import EmailMessage
from html.parser import HTMLParser

HOST = "imap.gmail.com"
MOST = 40  # newest emails shown for each account
imaplib._MAXLINE = max(imaplib._MAXLINE, 10_000_000)


class Problem(Exception):
    """Something to tell the person in plain words."""


# ---------- keeping the app password safe ----------

class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(name, raw):
    source = Blob(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    if not getattr(ctypes.windll.crypt32, name)(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):
        raise Problem("Windows could not unlock the saved app password. Remove the account and add it again.")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def lock(text):
    """Only this Windows account on this computer can unlock it again."""
    return base64.b64encode(_dpapi("CryptProtectData", text.encode())).decode()


def unlock(text):
    return _dpapi("CryptUnprotectData", base64.b64decode(text)).decode()


# ---------- reading ----------

def dial():
    return imaplib.IMAP4_SSL(HOST, timeout=25)


def connect(account):
    secret = unlock(account["secret"])
    try:
        box = dial()
    except OSError:
        raise Problem("Gmail could not be reached. Check the internet connection.") from None
    try:
        box.login(account["address"], secret)
    except imaplib.IMAP4.error:
        hang_up(box)
        raise Problem(f"Gmail did not accept the app password for {account['address']}.") from None
    except (OSError, UnicodeError):
        hang_up(box)
        raise Problem("Gmail could not be reached. Check the internet connection.") from None
    return box


def hang_up(box):
    try:
        box.logout()
    except (imaplib.IMAP4.error, OSError):
        pass


def quoted(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def load(account):
    """Return (emails newest first, the inbox's id, its highest email number). Emails stay unread."""
    box = connect(account)
    try:
        label = account.get("label") or ""
        try:
            ok, _ = box.select(quoted(label or "INBOX"), readonly=True)
        except (imaplib.IMAP4.error, UnicodeError):
            ok = "NO"
        if ok != "OK":
            raise Problem(f'There is no label called "{label}" in {account["address"]}.')
        validity = (box.response("UIDVALIDITY")[1] or [b""])[0] or b""
        if "X-GM-EXT-1" in box.capabilities:
            words = "newer_than:60d" if label else "newer_than:30d -category:promotions -category:social"
            ok, found = box.uid("SEARCH", "X-GM-RAW", quoted(words))
        else:
            ok, found = box.uid("SEARCH", "SINCE", (datetime.now() - timedelta(days=30)).strftime("%d-%b-%Y"))
        numbers = sorted(int(n) for n in (found[0] or b"").split())
        mails = []
        if numbers:
            ok, parts = box.uid("FETCH", ",".join(map(str, numbers[-MOST:])), "(UID FLAGS BODY.PEEK[]<0.200000>)")
            for n, part in enumerate(parts):
                if isinstance(part, tuple):
                    after = parts[n + 1] if n + 1 < len(parts) and isinstance(parts[n + 1], bytes) else b""
                    one = understand(part[0] + b" " + after, part[1], account["address"])
                    if one:
                        mails.append(one)
        mails.sort(key=lambda m: m["when"], reverse=True)
        return mails, validity.decode("ascii", "replace"), numbers[-1] if numbers else 0
    except (imaplib.IMAP4.error, OSError):
        raise Problem(f"Reading {account['address']} did not work. It will be tried again later.") from None
    finally:
        hang_up(box)


class Words(HTMLParser):
    """The readable words of an HTML email."""

    def __init__(self):
        super().__init__()
        self.out, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head", "title"):
            self.hidden += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "table"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head", "title"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, text):
        if not self.hidden:
            self.out.append(re.sub(r"\s+", " ", text))


def clean(text):
    text = re.sub(r"[^\S\n]+", " ", re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", text.replace("\r\n", "\n").replace("\xa0", " ")))
    return re.sub(r"\n\s*\n\s*(?:\n\s*)*", "\n\n", text).strip()


def line(value):
    return " ".join(clean(str(value or "")).split())


def understand(facts, raw, own):
    """Turn one raw email into what the page needs, or None for the person's own and unreadable ones."""
    try:
        number = re.search(rb"UID (\d+)", facts)
        m = email.message_from_bytes(raw, policy=email.policy.default)
        name, address = email.utils.parseaddr(line(m["From"]))
        reply_to = email.utils.parseaddr(line(m["Reply-To"]))[1] or address
        if not number or "@" not in address or address.lower() == own.lower():
            return None
        try:
            when = email.utils.parsedate_to_datetime(line(m["Date"]))
            when = when.astimezone().replace(tzinfo=None) if when.tzinfo else when
        except (TypeError, ValueError, OverflowError, OSError):
            when = datetime.now()
        text, files = "", []
        try:
            part = m.get_body(preferencelist=("plain", "html"))
            text = part.get_content() if part else ""
            if part and part.get_content_type() == "text/html":
                words = Words()
                words.feed(text)
                text = "".join(words.out)
            files = [line(a.get_filename()) or "a file" for a in m.iter_attachments()]
        except (LookupError, ValueError, KeyError, AttributeError, TypeError):
            text = text or "(This email could not be read here. Open it in Gmail.)"
        return {"key": f"{own}|{int(number[1])}", "account": own, "uid": int(number[1]), "seen": rb"\Seen" in facts,
                "name": name or address, "address": address, "reply_to": reply_to, "subject": line(m["Subject"]) or "(no subject)",
                "when": when, "text": clean(text)[:30000] or "(This email has no text.)", "files": files,
                "id": line(m["Message-ID"]), "references": line(m["References"])}
    except Exception:  # one odd email must not hide the others
        return None


# ---------- drafts ----------

def compose(mail, text):
    """The reply, from the address the customer wrote to."""
    if not re.fullmatch(r"[^\s<>,;:\"()\[\]\\@]+@[^\s<>,;:\"()\[\]\\@]+", mail["reply_to"]):
        raise Problem("The customer's address does not look right, so the draft was not saved. Reply in Gmail instead.")
    m = EmailMessage(policy=email.policy.SMTP)
    try:
        m["To"] = Address(mail["name"] if mail["reply_to"] == mail["address"] else "", addr_spec=mail["reply_to"])
    except (ValueError, email.errors.MessageError):
        m["To"] = mail["reply_to"]
    m["From"] = mail["account"]
    subject = mail["subject"]
    m["Subject"] = subject if re.match(r"re:", subject, re.I) else "Re: " + subject
    m["Date"] = email.utils.localtime()
    m["Message-ID"] = email.utils.make_msgid(domain=mail["account"].split("@")[1])
    if mail["id"]:
        m["In-Reply-To"] = mail["id"]
        m["References"] = " ".join((mail["references"].split() + [mail["id"]])[-10:])
    m.set_content(text.strip() + "\n")
    return m.as_bytes()


def save_draft(account, mail, text):
    raw = compose(mail, text)
    box = connect(account)
    try:
        folder = "[Gmail]/Drafts"
        for row in box.list()[1] or []:  # it has another name when Gmail is not in English
            found = re.match(rb'\((.*?)\) (?:"(?:[^"\\]|\\.)*"|NIL) (.+)$', row or b"") if isinstance(row, bytes) else None
            if found and rb"\Drafts" in found[1]:
                folder = found[2].decode("ascii", "replace").strip().strip('"')
        ok, _ = box.append(quoted(folder), r"(\Draft \Seen)", None, raw)
        if ok != "OK":
            raise Problem("Gmail did not save the draft. Try again.")
    except (imaplib.IMAP4.error, OSError):
        raise Problem("Gmail did not save the draft. Try again.") from None
    finally:
        hang_up(box)
