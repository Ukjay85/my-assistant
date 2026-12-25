"""My Assistant: task reminders and a once-a-day item search. Double-click to start."""
import gc
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.parse
import webbrowser
import winsound
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from tkinter import messagebox, ttk

import cheapest
import core
import mail
import messages
import sites
import tray
import watch
import writer

HERE = os.path.dirname(os.path.abspath(__file__))
# A copy put in by the installer keeps its saved file outside the program folder, so an update never touches it.
INSTALLED = os.path.exists(os.path.join(HERE, "installed.txt"))
HOME = os.path.join(os.environ.get("APPDATA") or HERE, "My Assistant") if INSTALLED else HERE
DATA = os.environ.get("ASSISTANT_DATA", os.path.join(HOME, "assistant_data.json"))
PORT = int(os.environ.get("ASSISTANT_PORT", "47615"))
HELLO = b"my-assistant"
# Changes whenever the app's files do, so a newer copy can tell it should take over.
VERSION = os.environ.get("ASSISTANT_VERSION") or str(max(
    os.stat(os.path.join(HERE, f)).st_mtime_ns for f in ("assistant.pyw", "core.py", "cheapest.py", "mail.py", "messages.py",
                                         "sites.py", "tray.py", "watch.py", "writer.py")))
ICON = os.path.join(HERE, "assets", "logo.ico")
CHIME = os.path.join(HERE, "assets", "chime.wav")
CHIME_NAME = "Bell chime"
MEDIA = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Media")
BG, CARD, INK, SOFT, LINE = "#f3f6f4", "#ffffff", "#1d2a25", "#5a6a63", "#d9e1dd"
ACCENT, MENU, MENU_ON, GOLD = "#1f6f54", "#173d31", "#26604c", "#f7be43"
EVERY = [("Just once", 0), ("Every 5 minutes", 5), ("Every 10 minutes", 10),
         ("Every 15 minutes", 15), ("Every 20 minutes", 20), ("Every 30 minutes", 30),
         ("Every 45 minutes", 45), ("Every hour", 60), ("Every 2 hours", 120)]


def every_label(minutes):
    return dict((m, t) for t, m in EVERY).get(minutes, f"Every {minutes} minutes")


def day_label(task):
    if task.get("date"):
        return datetime.fromisoformat(task["date"]).strftime("%b %d, %Y")
    days = task["days"]
    if len(days) == 7:
        return "Every day"
    if days == [0, 1, 2, 3, 4]:
        return "Weekdays"
    return ", ".join(core.DAYS[d] for d in days)


def money(value):
    return "" if value is None else f"${value:,.2f}"


def tick(parent, text, variable, command=None, bg=BG):
    """A check box with a normal Windows tick."""
    return tk.Checkbutton(parent, text=text, variable=variable, command=command, bg=bg, activebackground=bg,
                          fg=INK, activeforeground=INK, selectcolor=CARD, font=("Segoe UI", 10), bd=0,
                          highlightthickness=1, highlightbackground=bg, highlightcolor=SOFT)


def windows_sounds():
    """The names of the sounds that come with Windows."""
    try:
        return sorted((f[:-4] for f in os.listdir(MEDIA) if f.lower().endswith(".wav")), key=str.lower)
    except OSError:
        return []


def cost(w, value):
    return money(value) if w["currency"] == "USD" else f"{value:,.2f} {w['currency']}"


def read_target(text):
    """An empty box means no target."""
    text = text.strip().lstrip("$")
    value = core.price_of(text) if text else None
    if text and (value is None or not 0 < value < float("inf")):
        raise ValueError("The target price needs to be a number, such as 25.")
    return value


def split_list(text):
    return [p.strip() for p in text.replace("\n", ",").split(",") if p.strip()]


class Dialog(tk.Toplevel):
    """A small form. Subclasses fill self.form and return a result from read()."""

    def __init__(self, app, title):
        super().__init__(app, bg=BG, padx=18, pady=14)
        self.app, self.row = app, 0
        self.title(title)
        self.transient(app)
        self.resizable(False, False)
        self.form = ttk.Frame(self)
        self.form.pack(fill="both")
        self.build()
        self.error = ttk.Label(self, foreground="#b42318", wraplength=430)
        self.error.pack(fill="x", pady=(8, 0))
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(8, 0))
        self.save_button = ttk.Button(bar, text="Save", style="Main.TButton", command=self.save)
        self.save_button.pack(side="right")
        self.cancel_button = ttk.Button(bar, text="Cancel", command=self.destroy)
        self.cancel_button.pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: None if isinstance(e.widget, tk.Text) else self.save())
        self.geometry(f"+{app.winfo_rootx() + 60}+{app.winfo_rooty() + 40}")
        self.grab_set()

    def add(self, label, widget, hint=None):
        ttk.Label(self.form, text=label).grid(row=self.row, column=0, sticky="nw", pady=6, padx=(0, 14))
        widget.grid(row=self.row, column=1, sticky="w", pady=(6, 0 if hint else 6))
        self.row += 1
        if hint:
            ttk.Label(self.form, text=hint, style="Soft.TLabel", wraplength=340).grid(
                row=self.row, column=1, sticky="w", pady=(0, 6))
            self.row += 1
        return widget

    def entry(self, label, value, width=44, hint=None):
        e = ttk.Entry(self.form, width=width)
        e.insert(0, value)
        return self.add(label, e, hint)

    def save(self):
        try:
            self.read()
        except ValueError as e:
            self.error["text"] = str(e)
            return
        self.app.store()
        self.app.refresh()
        self.destroy()


class TaskDialog(Dialog):
    def __init__(self, app, task=None):
        self.task = task
        super().__init__(app, "Change task" if task else "New task")

    def build(self):
        t = self.task or {"name": "", "days": list(range(7)), "date": None,
                          "start": "09:00", "end": "17:00", "every": 15}
        self.name = self.entry("Task", t["name"])
        self.name.focus_set()
        self.every = self.add("Remind me", ttk.Combobox(self.form, values=[n for n, _ in EVERY], width=22),
                              "Pick one, or type any number of minutes.")
        self.every.set(every_label(t["every"]))
        self.start = self.entry("Start time", core.show_time(t["start"]), 12)
        self.end = self.entry("Stop time", core.show_time(t["end"]), 12, "Not used for a task that reminds just once.")
        box = ttk.Frame(self.form)
        self.days = []
        for i, d in enumerate(core.DAYS):
            v = tk.BooleanVar(self, i in t["days"])
            tick(box, d, v).pack(side="left", padx=(0, 6))
            self.days.append(v)
        self.add("Days", box)
        self.date = self.entry("Or one date", t["date"] or "", 12,
                               "Optional, like 2026-12-31. This is used instead of the days.")

    def read(self):
        name = self.name.get().strip()
        if not name:
            raise ValueError("Give the task a name.")
        text = self.every.get().strip()
        every = dict(EVERY).get(text)
        if every is None:
            digits = "".join(c if c.isdigit() else " " for c in text).split()
            if len(digits) != 1 or "hour" in text.lower() or not 1 <= int(digits[0]) <= 1440:
                raise ValueError("For the reminder, type a number of minutes, such as 15.")
            every = int(digits[0])
        start, end = core.parse_time(self.start.get()), core.parse_time(self.end.get())
        if every and end <= start:
            raise ValueError("The stop time needs to be later than the start time.")
        days = [i for i, v in enumerate(self.days) if v.get()]
        one = self.date.get().strip() or None
        if one:
            try:
                one = date.fromisoformat(one).isoformat()
            except ValueError:
                raise ValueError("Write the date like 2026-12-31.") from None
        elif not days:
            raise ValueError("Choose at least one day, or type a date.")
        now = datetime.now()
        new = {"name": name, "days": days, "date": one, "start": start, "end": end, "every": every}
        fresh = dict(new, on=True, done_on=None, snooze=None, last=now.isoformat())
        if core.next_time(fresh, now) is None:
            raise ValueError("That date and time have already passed.")
        if self.task:
            self.task.update(new, snooze=None, last=now.isoformat())
        else:
            self.app.data["tasks"].append(fresh)


class ItemDialog(Dialog):
    def __init__(self, app, item):
        self.item = item
        super().__init__(app, "Edit search")

    def build(self):
        i = self.item
        self.name = self.entry("Name", i["name"])
        self.name.focus_set()
        self.price = self.entry("Highest price", "" if i["max_price"] is None else f"{i['max_price']:g}", 12, "Optional.")
        basic = self.form
        self.more_button = ttk.Button(self, text="More options", command=self.more)
        self.more_button.pack(anchor="w", pady=(6, 0))
        self.form = self.extra = ttk.Frame(self)
        self.phrases = self.entry("Search words", ", ".join(p for p in i["phrases"] if p),
                                  hint="Separate with commas. Leave empty to search for the name.")
        self.skip = self.entry("Skip if it says", ", ".join(i["skip"]), hint="Separate with commas.")
        self.sites = tk.Text(self.form, width=44, height=6, font=("Segoe UI", 10), relief="solid", bd=1)
        self.sites.insert("1.0", "\n".join(i["sites"]))
        self.add("Shops", self.sites, "One per line, such as woodcraft.com. You can also paste a full page address.")
        self.form = basic

    def more(self):
        self.extra.pack(fill="both", after=self.more_button, pady=(6, 0))
        self.more_button.configure(state="disabled")

    def read(self):
        name = self.name.get().strip()
        phrases = split_list(self.phrases.get())
        if not phrases or phrases == [core.without_size(self.item["name"])]:
            phrases = [core.without_size(name)]  # the words follow the name unless they were changed
        if not name:
            raise ValueError("Type what to look for.")
        if any(i["name"].lower() == name.lower() and i is not self.item for i in self.app.data["items"]):
            raise ValueError("You already have an item with that name.")
        sites = [s.strip() for s in self.sites.get("1.0", "end").splitlines() if s.strip()]
        if not sites:
            raise ValueError("Add at least one shop under More options.")
        for s in sites:
            url = urllib.parse.urlsplit(core.split_site(s)[1])
            if url.scheme not in ("http", "https") or "." not in url.netloc or " " in s:
                raise ValueError(f'"{s}" is not a web address.')
        price = self.price.get().strip().lstrip("$")
        limit = core.price_of(price) if price else None
        if price and (limit is None or not 0 < limit < float("inf")):
            raise ValueError("The highest price needs to be a number, such as 25.")
        new = {"name": name, "phrases": phrases, "skip": split_list(self.skip.get()),
               "max_price": limit, "sites": sites}
        old = self.item["name"]
        if old != name:
            self.app.data["finds"] = {
                (name + k[len(old):] if f["item"] == old else k):
                (dict(f, item=name) if f["item"] == old else f)
                for k, f in self.app.data["finds"].items()}
        self.item.update(new)


class SitesDialog(Dialog):
    """The person's own sites. Changes are kept at once."""

    def __init__(self, app):
        super().__init__(app, "My sites")
        self.cancel_button.pack_forget()
        self.save_button.configure(text="Done")

    def build(self):
        wide = int(440 * self.app.scale)
        ttk.Label(self.form, wraplength=wide, justify="left",
                  text="These sites are included in every search and marked with a star, so you can compare.").pack(anchor="w")
        row = ttk.Frame(self.form)
        row.pack(fill="x", pady=(12, 0))
        self.address = ttk.Entry(row, font=("Segoe UI", 12))
        self.address.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        self.address.focus_set()
        self.address.bind("<Return>", lambda e: (self.add_site(), "break")[1])
        self.add_button = ttk.Button(row, text="Add site", style="Main.TButton", command=self.add_site)
        self.add_button.pack(side="left")
        self.note = ttk.Label(self.form, text="For example: interstateplastics.com", style="Soft.TLabel", wraplength=wide,
                              justify="left")
        self.note.pack(anchor="w", pady=(6, 10))
        self.list = ttk.Frame(self.form)
        self.list.pack(fill="x")
        self.show_sites()

    def show_sites(self):
        for old in self.list.winfo_children():
            old.destroy()
        for site in self.app.data["my_sites"]:
            row = tk.Frame(self.list, bg=CARD, highlightthickness=1, highlightbackground=LINE)
            row.pack(fill="x", pady=(0, 6))
            tk.Label(row, text="\u2605  " + core.host_of(site), bg=CARD, fg=INK, font=("Segoe UI", 11)).pack(
                side="left", padx=12, pady=8)
            ttk.Button(row, text="Remove", command=lambda s=site: self.remove(s)).pack(side="right", padx=6, pady=4)

    def add_site(self):
        if str(self.add_button["state"]) == "disabled":
            return
        text = self.address.get().strip()
        url = urllib.parse.urlsplit(core.split_site(text)[1])
        if not text or url.scheme not in ("http", "https") or "." not in url.netloc or " " in text:
            self.note["text"] = "Type a site's address, such as interstateplastics.com."
            return
        site = url.netloc.lower()  # the whole site, even if a longer link was pasted
        if core.host_of(site) in {core.host_of(s) for s in self.app.data["my_sites"]}:
            self.note["text"] = "That site is already on your list."
            return
        self.add_button["state"] = "disabled"
        self.note["text"] = f"Trying a search on {site}. This can take a few seconds..."
        item = self.app.current or (self.app.data["items"] or [{"phrases": ["wood"]}])[0]
        phrase = item["phrases"][0]

        def run():
            try:
                answer = sites.check(site, phrase)
            except Exception as e:  # a strange site must not leave the button stuck
                answer = False, f"Not added. That site could not be read ({type(e).__name__}).", site
            self.app.inbox.put(("site", (self, answer)))
        threading.Thread(target=run, daemon=True).start()

    def checked(self, answer):
        good, text, site = answer
        if good and site not in self.app.data["my_sites"]:
            self.app.data["my_sites"].append(site)
            self.app.store()
            self.app.refresh_searches()
        if self.winfo_exists():
            self.add_button["state"] = "normal"
            self.note["text"] = text
            if good:
                self.address.delete(0, "end")
            self.show_sites()

    def remove(self, site):
        self.app.data["my_sites"].remove(site)
        self.app.store()
        self.app.refresh_searches()
        self.show_sites()

    def read(self):
        pass


class MessageDialog(Dialog):
    """A saved message."""

    def __init__(self, app, message=None, text=""):
        self.message, self.text = message, message["text"] if message else text
        super().__init__(app, "Edit saved message" if message else "Save a message")

    def build(self):
        self.name = self.entry("Button name", self.message["name"] if self.message else "")
        self.name.focus_set()
        self.words = tk.Text(self.form, width=50, height=11, font=("Segoe UI", 10), relief="solid", bd=1, wrap="word",
                             undo=True)
        self.words.insert("1.0", self.text)
        self.add("Message", self.words, "{product}, {price}, {shop} and {link} are filled in from the search "
                 "result you choose.")

    def read(self):
        name, text = " ".join(self.name.get().split()), self.words.get("1.0", "end").strip()
        if not name:
            raise ValueError("Type a short name for the button.")
        if not text:
            raise ValueError("Type the message.")
        if any(m["name"].lower() == name.lower() and m is not self.message for m in self.app.data["messages"]):
            raise ValueError("You already have a saved message with that name.")
        if self.message:
            self.message.update(name=name, text=text)
        else:
            self.message = {"name": name, "text": text}
            self.app.data["messages"].append(self.message)
        self.app.pick_message(self.message, ask=False)


class AccountsDialog(Dialog):
    """Email accounts to read. Changes are kept at once."""

    def __init__(self, app):
        super().__init__(app, "Email accounts")
        self.cancel_button.pack_forget()
        self.save_button.configure(text="Done")

    def build(self):
        wide = int(470 * self.app.scale)
        ttk.Label(self.form, wraplength=wide, justify="left", text="Each Gmail account needs an app password: a separate "
                  "16-letter password you make in your Google account. It is not your normal password.").pack(anchor="w")
        ttk.Button(self.form, text="Make an app password", command=lambda: webbrowser.open(
            "https://myaccount.google.com/apppasswords")).pack(anchor="w", pady=(8, 10))
        self.boxes = []
        for label, hidden in (("Gmail address", ""), ("App password", "\u2022"), ("Only show this Gmail label (optional)", "")):
            ttk.Label(self.form, text=label).pack(anchor="w")
            box = ttk.Entry(self.form, font=("Segoe UI", 12), show=hidden)
            box.pack(fill="x", ipady=3, pady=(2, 8))
            box.bind("<Return>", lambda e: (self.add_account(), "break")[1])
            self.boxes.append(box)
        self.add_button = ttk.Button(self.form, text="Add account", style="Main.TButton", command=self.add_account)
        self.add_button.pack(anchor="w")
        self.note = ttk.Label(self.form, style="Soft.TLabel", wraplength=wide, justify="left",
                              text="The app password is kept locked on this computer. The app can read email and save drafts. "
                                   "It never sends, deletes or marks anything.")
        self.note.pack(anchor="w", pady=(8, 10))
        self.list = ttk.Frame(self.form)
        self.list.pack(fill="x")
        self.show_accounts()

    def show_accounts(self):
        for old in self.list.winfo_children():
            old.destroy()
        for account in self.app.data["mail_accounts"]:
            row = tk.Frame(self.list, bg=CARD, highlightthickness=1, highlightbackground=LINE)
            row.pack(fill="x", pady=(0, 6))
            text = account["address"] + (f'  \u00b7  label {account["label"]}' if account["label"] else "")
            tk.Label(row, text=text, bg=CARD, fg=INK, font=("Segoe UI", 11)).pack(side="left", padx=12, pady=8)
            ttk.Button(row, text="Remove", command=lambda a=account: self.remove(a)).pack(side="right", padx=6, pady=4)

    def add_account(self):
        address, secret, label = (b.get().strip() for b in self.boxes)
        secret = "".join(secret.split())
        if str(self.add_button["state"]) == "disabled":
            return
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", address):
            self.note["text"] = "Type the full Gmail address."
        elif any(a["address"].lower() == address.lower() for a in self.app.data["mail_accounts"]):
            self.note["text"] = "That account is already added."
        elif not re.fullmatch(r"[A-Za-z]{16}", secret):
            self.note["text"] = "An app password is 16 letters. Your normal Gmail password will not work here."
        else:
            self.add_button["state"] = "disabled"
            self.note["text"] = "Connecting to Gmail..."

            def run():
                try:
                    account = {"address": address, "secret": mail.lock(secret), "label": label, "box": "", "newest": 0}
                    answer = account, mail.load(account)
                except mail.Problem as e:
                    answer = None, str(e)
                except Exception as e:  # a strange answer must not leave the button stuck
                    answer = None, f"That did not work ({type(e).__name__})."
                self.app.inbox.put(("account", (self, *answer)))
            threading.Thread(target=run, daemon=True).start()

    def checked(self, account, answer):
        if account:
            found, account["box"], account["newest"] = answer
            self.app.data["mail_accounts"].append(account)
            self.app.mails.update({m["key"]: m for m in found})
            self.app.store()
            self.app.refresh_inbox()
        if self.winfo_exists():
            self.add_button["state"] = "normal"
            self.note["text"] = f"{account['address']} is connected." if account else answer
            if account:
                for box in self.boxes:
                    box.delete(0, "end")
            self.show_accounts()

    def remove(self, account):
        self.app.data["mail_accounts"].remove(account)
        self.app.mails = {k: m for k, m in self.app.mails.items() if m["account"] != account["address"]}
        self.app.store()
        self.app.close_mail()
        self.show_accounts()

    def read(self):
        pass


class FactsDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, "My business facts")

    def build(self):
        ttk.Label(self.form, wraplength=int(470 * self.app.scale), justify="left",
                  text="Claude uses these when it writes a reply: your name, prices, shipping times, return policy. "
                       "Leave out anything a customer should not hear.").pack(anchor="w", pady=(0, 8))
        self.words = tk.Text(self.form, width=58, height=14, font=("Segoe UI", 10), relief="solid", bd=1, wrap="word", undo=True)
        self.words.insert("1.0", self.app.data["business_facts"])
        self.words.pack()
        self.words.focus_set()

    def read(self):
        self.app.data["business_facts"] = self.words.get("1.0", "end").strip()


class TargetDialog(Dialog):
    def __init__(self, app, w):
        self.w = w
        super().__init__(app, "Target price")

    def build(self):
        ttk.Label(self.form, text=self.w["title"], wraplength=380).grid(row=0, column=0, columnspan=2, sticky="w")
        self.row = 1
        self.target = self.entry("Target price", "" if self.w["target"] is None else f"{self.w['target']:g}", 12,
                                 f"The price now is {cost(self.w, self.w['price'])}. Leave empty for any discount.")
        self.target.focus_set()

    def read(self):
        self.w["target"] = read_target(self.target.get())
        # The price now is on screen, so only a lower one needs a popup.
        self.w["told"] = self.w["price"] if watch.reasons(self.w) and self.w["in_stock"] else None


class SoundDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, "Reminder sound")

    def build(self):
        self.on = tk.BooleanVar(self, self.app.data["sound"])
        tick(self.form, "Play a sound with each reminder", self.on).pack(anchor="w")
        ttk.Label(self.form, text="Click a sound to hear it, then click Save.",
                  style="Soft.TLabel").pack(anchor="w", pady=(4, 8))
        box = ttk.Frame(self.form)
        box.pack(fill="both")
        self.list = tk.Listbox(box, width=44, height=14, font=("Segoe UI", 10), activestyle="none",
                               exportselection=False, bd=0, highlightthickness=1,
                               highlightbackground=LINE, highlightcolor=ACCENT,
                               selectbackground="#d5e8e0", selectforeground=INK)
        bar = ttk.Scrollbar(box, command=self.list.yview)
        self.list.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.list.pack(side="left", fill="both", expand=True)
        self.names = [""] + windows_sounds()
        self.list.insert("end", CHIME_NAME, *self.names[1:])
        now = self.app.data["sound_file"]
        at = self.names.index(now) if now in self.names else 0
        self.list.selection_set(at)
        self.list.activate(at)
        self.list.see(at)
        self.list.focus_set()
        self.list.bind("<<ListboxSelect>>", self.preview)

    def chosen(self):
        picked = self.list.curselection()
        return self.names[picked[0]] if picked else ""

    def preview(self, event=None):
        self.on.set(True)
        self.app.play_sound(self.chosen())

    def read(self):
        self.app.data.update(sound=self.on.get(), sound_file=self.chosen())

    def destroy(self):
        winsound.PlaySound(None, 0)  # stop a long sound when the window closes
        super().destroy()


class AlertPanel(tk.Toplevel):
    """The one small window, in the corner, that holds every alert. It has no taskbar button."""
    MOST = 4  # the rest wait their turn, so the panel always fits on the screen

    def __init__(self, app):
        super().__init__(app, bg=MENU, padx=2, pady=2)
        self.withdraw()
        self.app = app
        self.title("My Assistant alerts")
        self.attributes("-toolwindow", True)  # keeps it off the taskbar
        self.overrideredirect(True)  # no frame
        self.attributes("-topmost", True)
        head = tk.Frame(self, bg=MENU)
        head.pack(fill="x")
        name = tk.Label(head, text="My Assistant", bg=MENU, fg="white", font=("Segoe UI Semibold", 10), pady=6, padx=12)
        name.pack(side="left")
        self.more = tk.Label(head, bg=MENU, fg="#b9d3c8", font=("Segoe UI", 9), padx=12)
        self.more.pack(side="right")
        for part in (head, name, self.more):  # drag it by the top bar
            part.bind("<Button-1>", self.grab)
            part.bind("<B1-Motion>", self.drag)
        self.body = tk.Frame(self, bg=LINE)
        self.body.pack(fill="both")

    def grab(self, event):
        self.held = event.x_root - self.winfo_x(), event.y_root - self.winfo_y()

    def drag(self, event):
        self.geometry(f"+{event.x_root - self.held[0]}+{event.y_root - self.held[1]}")

    def arrange(self, alerts):
        """Show the newest alerts, newest at the top."""
        for old in self.body.winfo_children():
            old.pack_forget()
        newest = alerts[::-1]
        for alert in newest[:self.MOST]:
            alert.pack(fill="x", pady=(0, 1))
        waiting = len(newest) - self.MOST
        self.more["text"] = f"{waiting} more waiting" if waiting > 0 else ""
        if not alerts:
            self.withdraw()
            return
        self.update_idletasks()
        self.app.place_popups()
        self.deiconify()
        self.lift()


class Popup(tk.Frame):
    """One alert inside the panel. It stays until answered."""

    def __init__(self, app, title, text, buttons):
        super().__init__(app.panel.body, bg=CARD, padx=18, pady=14)
        self.app = app
        tk.Label(self, text=title, bg=CARD, fg=INK, font=("Segoe UI Semibold", 15),
                 wraplength=int(400 * app.scale), justify="left").pack(anchor="w")
        tk.Label(self, text=text, bg=CARD, fg=SOFT, font=("Segoe UI", 10),
                 wraplength=int(400 * app.scale), justify="left").pack(anchor="w", pady=(2, 12))
        bar = tk.Frame(self, bg=CARD)
        bar.pack(anchor="w")
        for n, (label, action) in enumerate(buttons):
            ttk.Button(bar, text=label, style="TButton" if n else "Main.TButton",
                       command=lambda a=action: (self.close(), a and a())).pack(side="left", padx=(0, 8))
        app.popups.append(self)
        app.panel.arrange(app.popups)

    def close(self):
        if self in self.app.popups:
            self.app.popups.remove(self)
            self.destroy()
            self.app.panel.arrange(self.app.popups)


class Cards(tk.Frame):
    """A scrolling stack of cards."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        self.bar = ttk.Scrollbar(self, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.moved)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.window, width=e.width))
        self.shown = None

    def moved(self, first, last):
        """Only show the scroll bar when there is something to scroll."""
        if float(first) <= 0 and float(last) >= 1:
            self.bar.pack_forget()
        else:
            self.bar.pack(side="right", fill="y", padx=(8, 0))
        self.bar.set(first, last)

    def wheel(self, event):
        if self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def fill(self, cards, empty):
        """cards: (title, detail, side note, faded, [(button, command, is main)])."""
        look = [c[:4] + ([b[0] for b in c[4]],) for c in cards]
        if look == self.shown:
            return
        self.shown = look
        for old in self.inner.winfo_children():
            old.destroy()
        if not cards:
            tk.Label(self.inner, text=empty, bg=BG, fg=SOFT, font=("Segoe UI", 12), justify="left").pack(
                anchor="w", pady=24)
        for title, detail, note, faded, buttons in cards:
            card = tk.Frame(self.inner, bg=CARD, highlightthickness=1, highlightbackground=LINE)
            card.pack(fill="x", pady=(0, 10))
            tk.Frame(card, bg=LINE if faded else ACCENT, width=5).pack(side="left", fill="y")
            body = tk.Frame(card, bg=CARD, padx=16, pady=12)
            body.pack(side="left", fill="both", expand=True)
            top = tk.Frame(body, bg=CARD)
            top.pack(fill="x")
            tk.Label(top, text=note, bg=CARD, fg=SOFT if faded else ACCENT,
                     font=("Segoe UI Semibold", 11)).pack(side="right", anchor="n", padx=(12, 0))
            name = tk.Label(top, text=title, bg=CARD, fg=SOFT if faded else INK, justify="left", anchor="w",
                            font=("Segoe UI Semibold", 14))
            name.pack(side="left", fill="x", expand=True)
            info = tk.Label(body, text=detail, bg=CARD, fg=SOFT, justify="left", anchor="w", font=("Segoe UI", 10))
            info.pack(fill="x", pady=(2, 10))
            for label in (name, info):
                label.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(120, e.width - 4)))
            row = tk.Frame(body, bg=CARD)
            row.pack(fill="x")
            for text, command, main in buttons:
                ttk.Button(row, text=text, command=command or "", state="normal" if command else "disabled",
                           style="Main.TButton" if main else "TButton").pack(side="left", padx=(0, 8))


class Chips(tk.Frame):
    """A row of buttons that wraps onto more lines when it needs to."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG, height=1)
        self.bind("<Configure>", lambda e: self.arrange())

    def fill(self, chips):
        """chips: (text, command, is the one on screen)."""
        for old in self.winfo_children():
            old.destroy()
        for text, command, on in chips:
            ttk.Button(self, text=text, command=command, style="Main.TButton" if on else "TButton")
        self.arrange()

    def arrange(self):
        x = y = line = 0
        for b in self.winfo_children():
            wide, line = b.winfo_reqwidth(), b.winfo_reqheight()
            if x and x + wide > self.winfo_width() > 1:
                x, y = 0, y + line + 8
            b.place(x=x, y=y)
            x += wide + 8
        if self.winfo_reqheight() != y + line:
            self.configure(height=y + line)


class App(tk.Tk):
    PAGES = [("tasks", "Tasks", "\uE73A"), ("search", "Search", "\uE721"), ("messages", "Messages", "\uE8BD"), ("inbox", "Inbox", "\uE715"),
             ("watch", "Watch a product", "\uE7B3"),
             ("settings", "Settings", "\uE713")]

    def __init__(self, server=None, hidden=False):
        super().__init__()
        self.withdraw()
        gc.disable()  # window parts must only be cleaned up on this thread; see work()
        self.data, warning = core.load(DATA)
        self.inbox, self.popups, self.task_popups = queue.Queue(), [], {}
        self.searching, self.retry_at = False, None
        self.scale = self.winfo_fpixels("1i") / 96
        self.title("My Assistant")
        width = min(int(1020 * self.scale), self.winfo_screenwidth() - 40)
        height = min(int(680 * self.scale), self.winfo_screenheight() - 100)
        self.geometry(f"{width}x{height}")
        self.minsize(min(width, int(900 * self.scale)), height)
        self.configure(bg=BG)
        self.protocol("WM_DELETE_WINDOW", self.hide)
        self.bind("<Unmap>", self.minimized)
        self.bind("<Control-n>", lambda e: self.add_task())
        self.bind("<MouseWheel>", self.wheel)
        self.style()
        self.panel = AlertPanel(self)
        self.build_menu()
        self.main = tk.Frame(self, bg=BG)
        self.main.pack(side="left", fill="both", expand=True)
        self.pages = {}
        self.build_tasks()
        self.build_search()
        self.build_messages()
        self.build_inbox()
        self.build_watch()
        self.build_settings()
        self.go("tasks")
        self.refresh()
        self.tray = tray.Tray(ICON, lambda: self.inbox.put(("show", None)), lambda: self.inbox.put(("quit", None)),
                              lambda: self.inbox.put(("add", None)))
        if hidden:
            self.hide()
        else:
            self.deiconify()
        if server:
            threading.Thread(target=self.listen, args=(server,), daemon=True).start()
        if warning:
            self.after(200, lambda: messagebox.showwarning("My Assistant", warning, parent=self))
        self.minute = None
        self.after(300, self.tick)

    # ----- look and layout -----

    def style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=INK, font=("Segoe UI", 10), bordercolor=LINE,
                    lightcolor=LINE, darkcolor=LINE, troughcolor=BG)
        s.configure("Soft.TLabel", foreground=SOFT, font=("Segoe UI", 10))
        s.configure("TEntry", padding=5, fieldbackground=CARD)
        s.configure("TCombobox", padding=5, fieldbackground=CARD, background=CARD, arrowsize=14)
        s.map("TCombobox", fieldbackground=[("readonly", CARD)], selectbackground=[("readonly", CARD)],
              selectforeground=[("readonly", INK)])
        s.configure("TButton", padding=(14, 7), background=CARD, lightcolor=CARD, darkcolor=CARD, bordercolor="#c3cec9")
        s.map("TButton", background=[("active", "#e6eeea")], lightcolor=[("active", "#e6eeea")],
              darkcolor=[("active", "#e6eeea")])
        for name, pad, size in (("Main", (14, 7), 10), ("Big", (28, 12), 14)):
            s.configure(name + ".TButton", background=ACCENT, foreground="white", padding=pad, bordercolor=ACCENT,
                        lightcolor=ACCENT, darkcolor=ACCENT, font=("Segoe UI Semibold", size))
            shades = [("disabled", "#9db5ac"), ("active", "#185a44")]
            s.map(name + ".TButton", background=shades, lightcolor=shades, darkcolor=shades, bordercolor=shades,
                  foreground=[("disabled", "white")])
        s.configure("TScrollbar", background="#c9d3ce", arrowcolor=SOFT, relief="flat")
        s.configure("Treeview", rowheight=int(32 * self.scale), background=CARD, fieldbackground=CARD)
        s.configure("Treeview.Heading", font=("Segoe UI Semibold", 10), padding=7, background="#e6ece9",
                    lightcolor="#e6ece9", darkcolor="#e6ece9")
        s.map("Treeview", background=[("selected", "#d5e8e0")], foreground=[("selected", INK)])

    def build_menu(self):
        side = tk.Frame(self, bg=MENU, width=int(210 * self.scale))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        size = 40 if self.scale < 1.25 else 60 if self.scale < 1.75 else 80
        head = tk.Frame(side, bg=MENU)
        head.pack(fill="x", padx=16, pady=(20, 22))
        try:
            self.iconbitmap(default=ICON)  # every window, including reminders
            self.iconbitmap(ICON)  # and this one directly, which the taskbar button uses
            self.logo = tk.PhotoImage(master=self, file=os.path.join(HERE, "assets", f"logo-{size}.png"))
            tk.Label(head, image=self.logo, bg=MENU).pack(side="left", padx=(0, 10))
        except tk.TclError:
            pass  # a missing picture must not stop reminders
        tk.Label(head, text="My\nAssistant", bg=MENU, fg="white", justify="left",
                 font=("Segoe UI Semibold", 13)).pack(side="left")
        self.menu = {}
        for name, text, icon in self.PAGES:
            row = tk.Frame(side, bg=MENU, cursor="hand2", takefocus=1, highlightthickness=1,
                           highlightbackground=MENU, highlightcolor="#8fc3ae")
            row.pack(fill="x")
            strip = tk.Frame(row, bg=MENU, width=5)
            strip.pack(side="left", fill="y")
            pic = tk.Label(row, text=icon, bg=MENU, fg="white", font=("Segoe MDL2 Assets", 14))
            pic.pack(side="left", padx=(14, 12), pady=13)
            label = tk.Label(row, text=text, bg=MENU, fg="white", font=("Segoe UI", 12))
            label.pack(side="left")
            for part in (row, strip, pic, label):
                part.bind("<Button-1>", lambda e, n=name: self.go(n))
            row.bind("<Return>", lambda e, n=name: self.go(n))
            row.bind("<space>", lambda e, n=name: self.go(n))
            self.menu[name] = (row, strip, pic, label)
        tk.Label(side, text="Closing the window hides it.\nClick the bell by the clock\nto open it again.",
                 bg=MENU, fg="#b9d3c8", justify="left", font=("Segoe UI", 9)).pack(
            side="bottom", anchor="w", padx=18, pady=18)

    def go(self, name):
        self.page = name
        for key, (row, strip, pic, label) in self.menu.items():
            shade = MENU_ON if key == name else MENU
            for part in (row, pic, label):
                part.configure(bg=shade)
            strip.configure(bg=GOLD if key == name else MENU)
            label.configure(font=("Segoe UI Semibold" if key == name else "Segoe UI", 12))
        for key, frame in self.pages.items():
            if key == name:
                frame.pack(fill="both", expand=True, padx=28, pady=(22, 20))
            else:
                frame.pack_forget()

    def new_page(self, name, title, about):
        f = self.pages[name] = tk.Frame(self.main, bg=BG)
        head = tk.Frame(f, bg=BG)
        head.pack(fill="x", pady=(0, 16))
        words = tk.Frame(head, bg=BG)
        words.pack(side="left")
        tk.Label(words, text=title, bg=BG, fg=INK, font=("Segoe UI Semibold", 20)).pack(anchor="w")
        tk.Label(words, text=about, bg=BG, fg=SOFT, font=("Segoe UI", 10)).pack(anchor="w")
        return f, head

    def wheel(self, event):
        cards = {"tasks": self.tasks, "watch": self.watches}.get(self.page)
        if cards:
            cards.wheel(event)

    def table(self, parent, columns, on_open):
        box = ttk.Frame(parent)
        box.pack(fill="both", expand=True)
        t = ttk.Treeview(box, columns=[c[0] for c in columns], show="headings", selectmode="browse")
        for name, width, grow in columns:
            t.heading(name, text=name, anchor="w")
            t.column(name, width=int(width * self.scale), stretch=grow, anchor="w")
        bar = ttk.Scrollbar(box, command=t.yview)
        t.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        t.bind("<Double-1>", lambda e: t.identify_row(e.y) and on_open())
        t.bind("<Return>", lambda e: on_open())
        return t

    def build_tasks(self):
        f, head = self.new_page("tasks", "Tasks", "Reminders pop up at the times you set.")
        ttk.Button(head, text="+  Add task", style="Big.TButton", command=self.add_task).pack(side="right")
        ttk.Button(head, text="Sound", command=lambda: SoundDialog(self)).pack(side="right", padx=14)
        self.tasks = Cards(f)
        self.tasks.pack(fill="both", expand=True)

    def build_search(self):
        f, head = self.new_page("search", "Search", "Type what you want to buy, or click a past search to run it again.")
        self.offers, self.current, self.today_text = {}, None, ""
        self.sites_button = ttk.Button(head, text="My sites", command=lambda: SitesDialog(self))
        self.sites_button.pack(side="right")
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill="x", pady=(0, 10))
        self.product = ttk.Entry(bar, font=("Segoe UI", 13))
        self.product.pack(side="left", fill="x", expand=True, padx=(0, 12), ipady=5)
        self.product.bind("<Return>", lambda e: self.find_cheapest())
        self.cheap_button = ttk.Button(bar, text="Search", style="Big.TButton", command=self.find_cheapest)
        self.cheap_button.pack(side="left")
        self.chips = Chips(f)
        self.chips.pack(fill="x", pady=(0, 8))
        self.cheap_status = ttk.Label(f, style="Soft.TLabel", wraplength=int(720 * self.scale))
        self.cheap_status.pack(fill="x", pady=(0, 8))
        # What can be done with the search on screen
        self.tools = tk.Frame(f, bg=BG)
        self.tools.pack(side="bottom", fill="x", pady=(10, 0))
        self.daily = tk.BooleanVar(self)
        self.daily_tick = tick(self.tools, "Check every day and tell me what's new", self.daily, self.set_daily)
        self.search_button = ttk.Button(self.tools, text="Check all daily searches now", command=self.search)
        self.item_buttons = [ttk.Button(self.tools, text=text, command=command) for text, command in (
            ("Remove", self.delete_item), ("Edit", lambda: ItemDialog(self, self.current)),
            ("Google it", self.wider))]
        self.message_button = ttk.Button(self.tools, text="Message shop", command=self.message_shop)
        self.cheap = self.table(f, [("Product", 160, True), ("Price", 70, False), ("Shipping", 80, False),
                                    ("Total", 70, False), ("Per pound", 80, False), ("What's changed", 130, False),
                                    ("Shop", 170, False)], self.open_offer)
        self.cheap.tag_configure("top", font=("Segoe UI Semibold", 10))
        self.cheap.tag_configure("unknown", foreground=SOFT)

    def build_messages(self):
        f, _ = self.new_page("messages", "Messages", "Click a saved message, or type a rough note and let Claude write it. "
                             "You always send it yourself.")
        self.picked, self.about, self.filled = None, None, ""
        self.message_chips = Chips(f)
        self.message_chips.pack(fill="x", pady=(0, 10))
        self.about_row = tk.Frame(f, bg=BG)
        self.about_row.pack(fill="x", pady=(0, 8))
        self.about_label = ttk.Label(self.about_row, style="Soft.TLabel", wraplength=int(600 * self.scale), justify="left")
        self.about_label.pack(side="left")
        self.about_clear = ttk.Button(self.about_row, text="Clear", command=self.clear_about)
        bottom = tk.Frame(f, bg=BG)
        bottom.pack(side="bottom", fill="x", pady=(10, 0))
        self.message_status = ttk.Label(bottom, style="Soft.TLabel", wraplength=int(720 * self.scale))
        self.message_status.pack(side="bottom", anchor="w", pady=(10, 0))
        ttk.Button(bottom, text="Open in Claude", style="Main.TButton", command=self.ask_claude).pack(side="left")
        ttk.Button(bottom, text="Copy", command=self.copy_message).pack(side="left", padx=8)
        ttk.Button(bottom, text="Open in email", command=self.email_message).pack(side="left")
        ttk.Button(bottom, text="Save as button", command=self.save_message).pack(side="right")
        self.saved_buttons = [ttk.Button(bottom, text="Remove", command=self.delete_message),
                              ttk.Button(bottom, text="Edit", command=lambda: MessageDialog(self, self.picked))]
        box = tk.Frame(f, bg=CARD, highlightthickness=1, highlightbackground="#c3cec9", highlightcolor=ACCENT)
        box.pack(fill="both", expand=True)
        bar = ttk.Scrollbar(box)
        bar.pack(side="right", fill="y")
        self.message = tk.Text(box, font=("Segoe UI", 12), wrap="word", relief="flat", bd=0, padx=14, pady=12, height=5,
                               bg=CARD, fg=INK, undo=True, yscrollcommand=bar.set)
        bar.configure(command=self.message.yview)
        self.message.pack(side="left", fill="both", expand=True)

    def build_inbox(self):
        f, head = self.new_page("inbox", "Inbox", "Customer emails from your accounts. Replies are saved as drafts for you to send.")
        self.mails, self.reading, self.replies = {}, None, {}
        self.mail_busy, self.mail_next, self.mail_text, self.writing = False, None, "", set()
        ttk.Button(head, text="Accounts", command=lambda: AccountsDialog(self)).pack(side="right")
        ttk.Button(head, text="My business facts", command=lambda: FactsDialog(self)).pack(side="right", padx=8)
        # The list of emails
        self.mail_list = tk.Frame(f, bg=BG)
        bar = tk.Frame(self.mail_list, bg=BG)
        bar.pack(fill="x", pady=(0, 8))
        self.mail_button = ttk.Button(bar, text="Check now", command=self.check_mail)
        self.mail_button.pack(side="right")
        self.mail_status = ttk.Label(bar, style="Soft.TLabel", wraplength=int(580 * self.scale), justify="left")
        self.mail_status.pack(side="left")
        self.mail_table = self.table(self.mail_list, [("From", 170, False), ("Subject", 260, True), ("Sent to", 190, False),
                                                      ("When", 110, False)], self.open_mail)
        self.mail_table.tag_configure("new", font=("Segoe UI Semibold", 10))
        self.mail_table.bind("<ButtonRelease-1>", lambda e: self.mail_table.identify_row(e.y) and self.open_mail())
        # One email and its reply
        self.mail_view = tk.Frame(f, bg=BG)
        top = tk.Frame(self.mail_view, bg=BG)
        top.pack(fill="x", pady=(0, 6))
        ttk.Button(top, text="\u2190  Back", command=self.close_mail).pack(side="left", padx=(0, 12))
        self.mail_title = tk.Label(top, bg=BG, fg=INK, font=("Segoe UI Semibold", 12), justify="left", anchor="w",
                                   wraplength=int(600 * self.scale))
        self.mail_title.pack(side="left", fill="x", expand=True)
        self.mail_from = ttk.Label(self.mail_view, style="Soft.TLabel", wraplength=int(720 * self.scale), justify="left")
        self.mail_from.pack(fill="x", pady=(0, 6))
        low = tk.Frame(self.mail_view, bg=BG)
        low.pack(side="bottom", fill="x", pady=(8, 0))
        self.save_reply_button = ttk.Button(low, text="Save to Drafts", style="Main.TButton", command=self.save_reply)
        self.save_reply_button.pack(side="left")
        ttk.Button(low, text="Copy", command=self.copy_reply).pack(side="left", padx=8)
        self.sign_in_button = ttk.Button(low, text="Sign in to Claude", command=self.sign_in)
        self.reply_status = ttk.Label(low, style="Soft.TLabel", wraplength=int(400 * self.scale), justify="left")
        self.reply_status.pack(side="left", padx=4)

        def box(height, grow, colour):
            outer = tk.Frame(self.mail_view, bg=CARD, highlightthickness=1, highlightbackground="#c3cec9", highlightcolor=ACCENT)
            outer.pack(fill="both", expand=grow)
            side = ttk.Scrollbar(outer)
            side.pack(side="right", fill="y")
            text = tk.Text(outer, font=("Segoe UI", 11), wrap="word", relief="flat", bd=0, padx=12, pady=8, height=height, bg=colour,
                           fg=INK, undo=True, yscrollcommand=side.set)
            side.configure(command=text.yview)
            text.pack(side="left", fill="both", expand=True)
            return text
        self.mail_words = box(7, True, "#fafcfb")
        ask = tk.Frame(self.mail_view, bg=BG)
        ask.pack(fill="x", pady=8)
        ttk.Label(ask, text="Your note").pack(side="left", padx=(0, 8))
        self.reply_note = ttk.Entry(ask, font=("Segoe UI", 11))
        self.reply_note.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 8))
        self.reply_note.bind("<Return>", lambda e: self.draft_reply())
        self.reply_button = ttk.Button(ask, text="Draft reply", style="Main.TButton", command=self.draft_reply)
        self.reply_button.pack(side="left")
        self.reply = box(7, True, CARD)
        self.mail_list.pack(fill="both", expand=True)

    def build_watch(self):
        f, head = self.new_page("watch", "Watch a product", "Get a popup when its price drops. Checked once a day.")
        self.check_button = ttk.Button(head, text="Check all now", command=lambda: self.check_watches(self.data["watches"]))
        self.check_button.pack(side="right")
        bar = tk.Frame(f, bg=BG)
        bar.pack(fill="x", pady=(0, 6))
        bar.columnconfigure(0, weight=1)
        ttk.Label(bar, text="Link to the product's page").grid(row=0, column=0, sticky="w")
        ttk.Label(bar, text="Target price (optional)").grid(row=0, column=1, sticky="w", padx=12)
        self.link = ttk.Entry(bar, font=("Segoe UI", 12))
        self.link.grid(row=1, column=0, sticky="ew", ipady=5)
        self.target = ttk.Entry(bar, width=14, font=("Segoe UI", 12))
        self.target.grid(row=1, column=1, padx=12, ipady=5, sticky="w")
        self.add_watch_button = ttk.Button(bar, text="Watch", style="Big.TButton", command=self.add_watch)
        self.add_watch_button.grid(row=1, column=2)
        for box in (self.link, self.target):
            box.bind("<Return>", lambda e: self.add_watch())
        self.watch_status = ttk.Label(f, style="Soft.TLabel", wraplength=int(720 * self.scale),
                                      text="If the product comes in sizes, pick yours on the shop's page before copying the link.")
        self.watch_status.pack(fill="x", pady=(0, 12))
        self.watches = Cards(f)
        self.watches.pack(fill="both", expand=True)

    def build_settings(self):
        f, _ = self.new_page("settings", "Settings", "Changes here are kept for next time.")

        def group(title, about):
            card = tk.Frame(f, bg=CARD, highlightthickness=1, highlightbackground=LINE, padx=18, pady=12)
            card.pack(fill="x", pady=(0, 10))
            tk.Label(card, text=title, bg=CARD, fg=INK, font=("Segoe UI Semibold", 12)).pack(anchor="w")
            note = tk.Label(card, text=about, bg=CARD, fg=SOFT, font=("Segoe UI", 10), justify="left",
                            wraplength=int(680 * self.scale))
            note.pack(anchor="w", pady=(0, 8))
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x")
            return row, note

        row, _ = group("Reminder sound", "Pick from the Windows sounds, or turn sound off.")
        ttk.Button(row, text="Choose sound", command=lambda: SoundDialog(self)).pack(side="left")

        row, self.time_note = group("Daily search time", "Searches ticked Check every day, and watched products, are checked at this time.")
        self.search_time = ttk.Entry(row, width=10)
        self.search_time.insert(0, core.show_time(self.data["search_time"]))
        self.search_time.pack(side="left", padx=(0, 8))
        self.search_time.bind("<Return>", lambda e: self.set_search_time())
        ttk.Button(row, text="Save time", command=self.set_search_time).pack(side="left")

        row, self.key_note = group("SerpApi key", "Optional. With a free key, Search compares the whole web and includes shipping. "
                                    "Without one, it checks your list of shops.")
        self.key = ttk.Entry(row, width=38, show="\u2022")
        self.key.insert(0, self.data["serpapi_key"])
        self.key.pack(side="left", padx=(0, 8))
        self.key_button = ttk.Button(row, text="Save key", command=self.save_key)
        self.key_button.pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Get a free key",
                   command=lambda: webbrowser.open("https://serpapi.com/users/sign_up")).pack(side="left")

        row, _ = group("Running the app", "Reminders only come while the app is running, even if it is hidden.")
        self.startup = tk.BooleanVar(self, os.path.exists(startup_link()))
        tick(row, "Start when I sign in to Windows", self.startup, self.set_startup, CARD).pack(side="left")
        ttk.Button(row, text="Quit the app", command=self.quit_app).pack(side="right")

    # ----- saving and drawing -----

    def fill(self, table, rows):
        chosen = table.selection()
        table.delete(*table.get_children())
        for key, values in rows:
            table.insert("", "end", iid=key, values=values)
        if chosen and table.exists(chosen[0]):
            table.selection_set(chosen[0])

    def store(self):
        try:
            core.save(DATA, self.data)
        except OSError as e:
            messagebox.showerror("My Assistant", f"Your changes could not be saved:\n{e}", parent=self)

    def refresh(self):
        self.refresh_tasks()
        self.refresh_watches()
        self.refresh_searches()
        self.refresh_messages()
        self.refresh_inbox()
        if self.current is None:
            self.open_today()

    def refresh_tasks(self):
        now, cards = datetime.now(), []
        for t in self.data["tasks"]:
            nxt, done = core.next_time(t, now), t.get("done_on") == now.date().isoformat()
            if not t["on"]:
                note = "Off"
            elif done:
                note = "Done until tomorrow" if not t.get("date") else "Done"
            elif nxt is None:
                note = "Finished"
            else:
                clock = core.show_time(nxt.strftime("%H:%M"))
                note = "Next: " + ("" if nxt.date() == now.date() else nxt.strftime("%a ")) + clock
            hours = core.show_time(t["start"])
            if t["every"]:
                hours += " to " + core.show_time(t["end"])
            buttons = [("Change", lambda t=t: TaskDialog(self, t), False),
                       ("Turn off" if t["on"] else "Turn on", lambda t=t: self.toggle_task(t), False),
                       ("Delete", lambda t=t: self.delete_task(t), False)]
            if t["on"] and done:
                # The first button stays put but does nothing, so a double-click cannot undo it.
                buttons.insert(0, ("Done for today", None, True))
                buttons.append(("Remind me again today", lambda t=t: self.undo_done(t), False))
            elif t["on"] and nxt:
                buttons.insert(0, ("Done for today", lambda t=t: self.done_task(t), True))
            cards.append((t["name"], "  \u00b7  ".join((every_label(t["every"]), hours, day_label(t))), note,
                          not t["on"] or done or nxt is None, buttons))
        self.tasks.fill(cards, "No tasks yet. Click Add task to make your first one.")

    def refresh_searches(self):
        """The row of buttons, and the choices for the search on screen."""
        count = len(self.data["my_sites"])
        self.sites_button["text"] = "\u2605  My sites" + (f" ({count})" if count else "")
        news = len(self.todays_finds())
        chips = [("Today's finds" + (f" ({news})" if news else ""), self.open_today, self.current is None)]
        for i in self.data["items"]:
            name = i["name"] if len(i["name"]) <= 32 else i["name"][:30] + "..."
            chips.append((name, lambda i=i: self.run_item(i), i is self.current))
        self.chips.fill(chips)
        for part in self.tools.winfo_children():
            part.pack_forget()
        if self.current is None:
            self.search_button.pack(side="right")
            self.message_button.pack(side="right", padx=8)
        else:
            self.daily.set(self.current.get("daily", True))
            self.daily_tick.pack(side="left")
            for button in self.item_buttons:
                button.pack(side="right", padx=(8, 0))
            self.message_button.pack(side="right")

    def todays_finds(self):
        """What the daily search found that is new or cheaper today, cheaper first."""
        today, rows = date.today().isoformat(), []
        own = {core.host_of(s) for s in self.data["my_sites"]}
        items = {i["name"]: i for i in self.data["items"] if i.get("daily", True)}
        for f in self.data["finds"].values():
            item = items.get(f["item"])
            if not item or not f["in_stock"] or f["last"] != today or not core.wanted(item, f):
                continue
            cheaper = f.get("changed") == today and f["price"] is not None and f["price"] < f["was"]
            if cheaper or f["first"] == today:
                note = "Cheaper, was " + money(f["was"]) if cheaper else "New"
                shop = f["site"].removeprefix("www.")
                rows.append((not cheaper, f["item"], f["title"].lower(), dict(
                    f, shop=shop, mine=shop in own, shipping=None, total=None, per_pound=None, note=note)))
        return [row[3] for row in sorted(rows, key=lambda row: row[:3])]

    def open_today(self):
        self.current = None
        rows = self.todays_finds()
        self.show_offers([], rows)
        last = self.data["last_search"]
        self.cheap_status["text"] = self.today_text or (
            "Nothing new or cheaper today." if last == date.today().isoformat() and not rows
            else "New or cheaper today. Double-click one to open its page." if rows
            else "Your daily searches show what is new or cheaper here.")
        self.refresh_searches()

    def refresh_messages(self):
        self.message_chips.fill([(m["name"], lambda m=m: self.pick_message(m), m is self.picked)
                                 for m in self.data["messages"]])
        for button in self.saved_buttons:
            button.pack_forget()
            if self.picked:
                button.pack(side="right", padx=(0, 8))
        if self.about:
            self.about_label["text"] = f'About: {self.about["product"]}, {self.about["price"] or "no price"}, ' \
                                       f'from {self.about["shop"]}'
            self.about_clear.pack(side="right")
        else:
            self.about_label["text"] = "To fill in a product's details, choose it on the Search page and click Message shop."
            self.about_clear.pack_forget()

    def refresh_inbox(self):
        today, rows = date.today(), sorted(self.mails.values(), key=lambda m: m["when"], reverse=True)
        self.fill(self.mail_table, [(m["key"], (m["name"], m["subject"], m["account"], core.show_time(m["when"].strftime("%H:%M"))
                                                if m["when"].date() == today else m["when"].strftime("%b %d"))) for m in rows])
        for m in rows:
            if not m["seen"]:
                self.mail_table.item(m["key"], tags=("new",))
        self.mail_status["text"] = self.mail_text or (
            "Click an email to read it and draft a reply." if rows else "No recent emails." if self.data["mail_accounts"]
            else "Click Accounts to connect your Gmail accounts.")
        self.mail_button["state"] = "disabled" if self.mail_busy or not self.data["mail_accounts"] else "normal"

    def refresh_watches(self):
        cards = []
        for w in self.data["watches"]:
            why = watch.reasons(w)
            note = cost(w, w["price"])
            if not w["in_stock"]:
                note += "  \u00b7  Out of stock"
            elif "target" in why:
                note += "  \u00b7  Target reached"
            elif why:
                note += "  \u00b7  On sale"
            regular = max(w["usual"], w["was"] or 0)
            facts = [w["url"].split("/")[2].removeprefix("www.")]
            if regular > w["price"]:
                facts.append("Usually " + cost(w, regular))
            facts.append("Target " + cost(w, w["target"]) if w["target"] else "Any discount")
            facts.append("Checked " + w["checked"])
            detail = "  \u00b7  ".join(facts)
            if w["error"]:
                detail += "\nLast check did not work: " + w["error"]
            cards.append((w["title"], detail, note, bool(w["error"]) or not w["in_stock"], [
                ("Open page", lambda w=w: webbrowser.open(w["url"]), True),
                ("Change target", lambda w=w: TargetDialog(self, w), False),
                ("Stop watching", lambda w=w: self.stop_watching(w), False)]))
        self.watches.fill(cards, "Nothing watched yet. Copy a product's link from your browser and paste it above.")

    # ----- buttons -----

    def finish(self, task):
        task["done_on"], task["snooze"] = date.today().isoformat(), None
        self.store()
        self.refresh_tasks()

    def done_task(self, t):
        self.close_popup(t)
        self.finish(t)

    def undo_done(self, t):
        t.update(done_on=None, last=datetime.now().isoformat())
        self.store()
        self.refresh_tasks()

    def toggle_task(self, t):
        self.close_popup(t)
        t.update(on=not t["on"], snooze=None, last=datetime.now().isoformat())
        self.store()
        self.refresh_tasks()

    def delete_task(self, t):
        if messagebox.askyesno("Delete task", f'Delete "{t["name"]}"?', parent=self):
            self.close_popup(t)
            self.data["tasks"].remove(t)
            self.store()
            self.refresh()

    def set_daily(self):
        i = self.current
        i["daily"] = self.daily.get()
        if not i["daily"]:
            self.data["finds"] = {k: f for k, f in self.data["finds"].items() if f["item"] != i["name"]}
        self.store()
        self.refresh_searches()

    def delete_item(self):
        i = self.current
        if not i.get("daily", True) or messagebox.askyesno(
                "Remove search", f'Remove "{i["name"]}" and stop checking it every day?', parent=self):
            self.data["items"].remove(i)
            self.data["finds"] = {k: f for k, f in self.data["finds"].items() if f["item"] != i["name"]}
            self.store()
            self.open_today()

    def wider(self):
        webbrowser.open("https://www.google.com/search?" + urllib.parse.urlencode(
            {"q": self.web_words(self.current), "udm": "28"}))

    def web_words(self, item):
        """What to type into Google: the name itself, or the first search words of an older item."""
        return item["name"] if item.get("strict") else item["phrases"][0]

    def chime(self):
        if self.data["sound"]:
            self.play_sound(self.data["sound_file"])

    def play_sound(self, name):
        chosen = [os.path.join(MEDIA, name + ".wav")] if name else []
        for path in chosen + [CHIME]:  # the chime steps in if a Windows sound is gone
            if os.path.exists(path):
                try:
                    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                    return
                except RuntimeError:
                    pass
        winsound.MessageBeep()

    def add_task(self):
        self.show("tasks")
        if self.grab_current() is None:  # not while another form is open
            TaskDialog(self)

    def typed(self):
        return self.message.get("1.0", "end").strip()

    def write_message(self, text):
        self.message.delete("1.0", "end")
        self.message.insert("1.0", text)
        self.filled = self.typed()

    def pick_message(self, m, ask=True):
        """Put a saved message in the box, without losing something typed by hand."""
        if ask and self.typed() not in ("", self.filled) and not messagebox.askyesno(
                "Replace your message", "Replace what you typed with this saved message?", parent=self):
            return
        self.picked = m
        self.write_message(messages.fill(m["text"], self.about))
        self.message_status["text"] = ""
        self.refresh_messages()

    def message_shop(self):
        chosen = self.cheap.selection()
        if not chosen:
            self.cheap_status["text"] = "Click a product in the list first, then Message shop."
            return
        o = self.offers[chosen[0]]
        self.set_about({"product": o["title"], "price": money(o["price"]), "shop": o["shop"], "link": o["url"]})
        self.go("messages")

    def clear_about(self):
        self.set_about(None)

    def set_about(self, about):
        self.about = about
        if self.picked and self.typed() in ("", self.filled):  # not changed by hand, so refill it
            self.write_message(messages.fill(self.picked["text"], about))
        self.message_status["text"] = ""
        self.refresh_messages()

    def save_message(self):
        text = self.typed()
        if self.picked and text == self.filled:
            text = self.picked["text"]  # keep the {product} words
        MessageDialog(self, text=text)

    def delete_message(self):
        if messagebox.askyesno("Remove message", f'Remove the saved message "{self.picked["name"]}"?', parent=self):
            self.data["messages"].remove(self.picked)
            self.picked = None
            self.store()
            self.refresh_messages()

    def copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def something_typed(self):
        if not self.typed():
            self.message_status["text"] = "Type a message or a rough note first."
        return self.typed()

    def copy_message(self):
        if self.something_typed():
            self.copy(self.typed())
            self.message_status["text"] = "Copied. Press Ctrl+V where you want to paste it."

    def hand_over(self, link, bare, text, done, program):
        """Open another program with the text in it. If the link cannot hold the text, paste it instead."""
        try:
            os.startfile(link or bare)
            self.message_status["text"] = done
        except OSError:
            self.message_status["text"] = f"{program} could not be opened. The text was copied, so you can paste it yourself."
        else:
            if link:
                return
            self.message_status["text"] = "This one is long, so it was copied instead. Press Ctrl+V to paste it in."
        self.copy(text)

    def ask_claude(self):
        note = self.something_typed()
        if note:
            text = messages.request(note, self.about)
            self.hand_over(messages.claude_link(text), "claude://claude.ai/new", text,
                           "Opened in Claude. Press send there, then copy the message it writes.", "Claude")

    def email_message(self):
        text = self.something_typed()
        if text:
            subject = "Question about " + self.about["product"] if self.about else ""
            self.hand_over(messages.email_link(subject, text), "mailto:", text,
                           "Opened in your email program. Add the address and send it from there.", "Your email program")

    def open_offer(self):
        chosen = self.cheap.selection()
        if chosen:
            url = self.offers[chosen[0]]["url"]
            if url.startswith(("https://", "http://")):
                webbrowser.open(url)

    def ask_serpapi(self, kind, job):
        """Run a SerpApi request in the background and put its answer in the inbox."""
        self.cheap_button["state"] = self.key_button["state"] = "disabled"

        def run():
            try:
                answer = job()
            except cheapest.Problem as e:
                answer = e
            except Exception as e:  # an unexpected reply must not leave the buttons stuck
                answer = cheapest.Problem(f"The reply could not be read ({type(e).__name__}).")
            self.inbox.put((kind, answer))
        threading.Thread(target=run, daemon=True).start()

    def save_key(self):
        key = self.key.get().strip()
        if not key:
            self.data["serpapi_key"] = ""
            self.store()
            self.key_note["text"] = "Key removed."
            return
        self.key_note["text"] = "Checking the key..."
        self.ask_serpapi("key", lambda: (key, cheapest.searches_left(key)))

    def find_cheapest(self):
        query = " ".join(self.product.get().split())
        if not query:
            self.cheap_status["text"] = "Type what you want to buy first."
        elif str(self.cheap_button["state"]) != "disabled":
            self.product.delete(0, "end")
            self.run_item(core.add_search(self.data, query))

    def run_item(self, item):
        """Run a new or remembered search."""
        if str(self.cheap_button["state"]) == "disabled":
            return
        self.current = item
        self.store()
        self.refresh_searches()
        self.show_offers([], [])
        self.cheap_status["text"] = f'Searching for "{item["name"]}"...'
        key, copy, words = self.data["serpapi_key"], dict(item), self.web_words(item)
        mine = list(self.data["my_sites"])

        def rows_of(hits):
            return [dict(cheapest.offer(h["title"], h["shop"], h["url"], h["price"], None), mine=h["mine"]) for h in hits]

        def job():
            trouble = ""
            if key:
                try:
                    found = cheapest.find(words, key, lambda hit: core.wanted(dict(copy, strict=False), hit))
                    try:
                        left = cheapest.searches_left(key)
                    except cheapest.Problem:
                        left = None
                    known, unknown = found
                    if mine:  # the whole web, plus the person's own sites
                        own = rows_of(core.look_up(dict(copy, sites=[]), mine)[0])
                        unknown = sorted(unknown + own, key=lambda o: (o["price"] is None, o["price"] or 0))
                    return item, (known, unknown), left, None
                except cheapest.Problem as e:
                    trouble = str(e) + " These are from your shops instead. "
            hits, failed = core.look_up(copy, mine)
            if failed and not hits:
                raise cheapest.Problem("The shops could not be reached. Check the internet connection.")
            return item, ([], rows_of(hits)), None, trouble
        self.ask_serpapi("cheap", job)

    def serpapi_answer(self, kind, answer):
        self.cheap_button["state"] = self.key_button["state"] = "normal"
        note = self.key_note if kind == "key" else self.cheap_status
        if isinstance(answer, cheapest.Problem):
            note["text"] = str(answer)
            return
        if kind == "key":
            self.data["serpapi_key"], left = answer
            self.store()
            text = "Key saved. Search now compares the whole web."
        else:
            item, (known, unknown), left, trouble = answer
            notes, since = core.compare(item, known + unknown, date.today().isoformat())
            for row, changed in zip(known + unknown, notes):
                row["note"] = changed
            self.store()
            stars = sum(bool(o.get("mine")) for o in known + unknown)
            if self.current is not item:  # another button was clicked meanwhile
                return
            self.show_offers(known, unknown)
            text = (trouble or "") + f"{len(known + unknown)} found, lowest price first. "
            if not known and not unknown:
                text = (trouble or "") + "Nothing matched. Try fewer or simpler words. "
            elif since:
                text += (f"Since {datetime.fromisoformat(since).strftime('%b %d')}: {notes.count('New')} new, "
                         f"{sum(n.startswith('Cheaper') for n in notes)} cheaper. ")
            if known:
                text += "Totals include shipping but not tax."
                if stars:
                    text += f" {stars} from your sites (\u2605), without shipping."
            elif unknown:
                text += "Shipping is not included, and prices may be for the smallest size."
                if stars:
                    text += f" {stars} from your sites (\u2605)."
        if left is not None:
            text += f" Searches left: {left}."
        note["text"] = text.strip()

    def show_offers(self, known, unknown):
        self.offers = {str(n): o for n, o in enumerate(known + unknown)}
        names = ["Product", "Price", "What's changed", "Shop"]
        self.cheap["displaycolumns"] = list(self.cheap["columns"]) if known else names
        self.cheap.delete(*self.cheap.get_children())
        for n, o in self.offers.items():
            top = o["total"] is not None
            ship = "Not listed" if not top else money(o["shipping"]) if o["shipping"] else "Free"
            self.cheap.insert("", "end", iid=n, tags=("top" if top else "unknown" if known else "",), values=(
                o["title"], "See page" if o["price"] is None else money(o["price"]), ship, money(o["total"]), money(o["per_pound"]),
                o.get("note", ""), ("\u2605 " if o.get("mine") else "") + o["shop"]))

    def add_watch(self):
        if str(self.add_watch_button["state"]) == "disabled":
            return
        try:
            url, target = watch.clean_url(self.link.get()), read_target(self.target.get())
        except ValueError as e:
            self.watch_status["text"] = str(e)
            return
        if any(w["url"] == url for w in self.data["watches"]):
            self.watch_status["text"] = "You are already watching that page."
            return
        self.add_watch_button["state"] = "disabled"
        self.watch_status["text"] = "Reading the page..."
        threading.Thread(target=lambda: self.inbox.put(("watch", (url, target, watch.read_all([url])[url]))),
                         daemon=True).start()

    def watch_added(self, url, target, answer):
        self.add_watch_button["state"] = "normal"
        if isinstance(answer, watch.Unreadable):
            self.watch_status["text"] = f"Not added. {answer}"
            return
        w = watch.start(url, answer, target, date.today().isoformat())
        self.data["watches"].append(w)
        self.store()
        self.refresh_watches()
        self.link.delete(0, "end")
        self.target.delete(0, "end")
        self.watch_status["text"] = f"Watching. The price now is {cost(w, w['price'])}."

    def stop_watching(self, w):
        if messagebox.askyesno("Stop watching", f'Stop watching "{w["title"]}"?', parent=self):
            self.data["watches"].remove(w)
            self.store()
            self.refresh_watches()

    def check_watches(self, watches):
        if not watches or str(self.check_button["state"]) == "disabled":
            return
        self.check_button["state"] = "disabled"
        self.watch_status["text"] = "Checking prices..."
        urls = [w["url"] for w in watches]
        threading.Thread(target=lambda: self.inbox.put(("watched", watch.read_all(urls))), daemon=True).start()

    def watches_checked(self, answers, now):
        """Save new prices and pop up for discounts. Return False if the internet seems to be down."""
        self.check_button["state"] = "normal"
        clock = core.show_time(now.strftime("%H:%M"))
        if answers and all(isinstance(a, watch.Unreadable) and a.offline for a in answers.values()):
            self.watch_status["text"] = f"No page could be reached at {clock}. Check the internet connection."
            return False
        deals = []
        for w in self.data["watches"]:
            if w["url"] in answers:
                result = watch.update(w, answers[w["url"]], now.date().isoformat())
                if result == "deal":
                    deals.append(w)
                elif result == "trouble":
                    Popup(self, "Cannot check a price", f'{w["title"]}\n{w["error"]} It has not worked for 3 days.',
                          [("See it", lambda: self.show("watch")), ("OK", None)])
        if answers:
            self.store()
            self.refresh_watches()
            self.watch_status["text"] = f"Checked at {clock}. New discounts: {len(deals)}."
        for w in deals if len(deals) <= 3 else []:
            regular = max(w["usual"], w["was"] or 0)
            text = "Now " + cost(w, w["price"])
            if regular > w["price"]:
                text += f", usually {cost(w, regular)} ({round(100 * (1 - w['price'] / regular))}% off)"
            if "target" in watch.reasons(w):
                text += f"\nReached your target of {cost(w, w['target'])}"
            Popup(self, "Price drop: " + w["title"], text,
                  [("Open page", lambda w=w: webbrowser.open(w["url"])), ("OK", None)])
        if len(deals) > 3:
            Popup(self, f"{len(deals)} watched products are discounted", "Open the list to see them.",
                  [("See them", lambda: self.show("watch")), ("Later", None)])
        if deals:
            self.chime()
        return True

    def set_search_time(self):
        try:
            self.data["search_time"] = core.parse_time(self.search_time.get())
        except ValueError as e:
            self.time_note["text"] = str(e)
            return
        self.search_time.delete(0, "end")
        self.search_time.insert(0, core.show_time(self.data["search_time"]))
        self.store()
        self.time_note["text"] = "Saved. The search will run daily at " + self.search_time.get() + "."

    def set_startup(self):
        try:
            if self.startup.get():
                make_link(startup_link(), " --hidden")
            elif os.path.exists(startup_link()):
                os.remove(startup_link())
        except (OSError, subprocess.SubprocessError) as e:
            messagebox.showerror("My Assistant", f"That did not work:\n{e}", parent=self)
        self.startup.set(os.path.exists(startup_link()))

    def quit_app(self):
        if messagebox.askyesno("Quit", "Quit? Reminders and the daily search stop until you open it again.", parent=self):
            self.destroy()

    # ----- the clock -----

    def tick(self):
        self.next_tick = self.after(250, self.tick)
        self.work(datetime.now())

    def work(self, now):
        while not self.inbox.empty():
            kind, value = self.inbox.get()
            if kind == "show":
                self.show()
            elif kind == "add":
                self.add_task()
            elif kind == "quit":
                self.destroy()
                return
            elif kind == "watch":
                self.watch_added(*value)
            elif kind == "site":
                value[0].checked(*value[1:])
            elif kind == "account":
                value[0].checked(*value[1:])
            elif kind == "mail":
                self.mail_checked(value, now)
            elif kind == "reply":
                self.reply_ready(*value)
            elif kind == "watched":
                self.watches_checked(value, now)
            elif kind in ("key", "cheap"):
                self.serpapi_answer(kind, value)
            else:
                self.search_finished(value[0], now, value[1])
        reminded = False
        for t in self.data["tasks"]:
            if core.is_due(t, now):
                core.mark_reminded(t, now)
                self.remind(t, now)
                reminded = True
        if reminded:
            self.store()
            self.chime()
        if reminded or now.minute != self.minute:
            self.minute = now.minute
            self.refresh_tasks()
            gc.collect()
        if self.data["mail_accounts"] and not self.mail_busy and (not self.mail_next or now >= self.mail_next):
            self.check_mail()
        if core.search_due(self.data, now) and not self.searching and (not self.retry_at or now >= self.retry_at):
            self.search()

    def close_popup(self, task):
        old = self.task_popups.pop(id(task), None)
        if old and old.winfo_exists():
            old.close()

    def remind(self, task, now):
        self.close_popup(task)
        text = core.show_time(now.strftime("%H:%M"))
        if task["every"]:
            text += "  ·  " + every_label(task["every"]) + " until " + core.show_time(task["end"])
        self.task_popups[id(task)] = Popup(self, task["name"], text, [
            ("Done for today", lambda: self.finish(task)),
            ("Snooze 5 min", lambda: self.snooze(task, 5)),
            ("Snooze 15 min", lambda: self.snooze(task, 15)),
            ("OK", None)])

    def snooze(self, task, minutes):
        task["snooze"] = (datetime.now() + timedelta(minutes=minutes)).isoformat()
        self.store()
        self.refresh_tasks()

    def place_popups(self):
        """Bottom right corner, just above the taskbar."""
        p, gap = self.panel, int(16 * self.scale)
        x = self.winfo_screenwidth() - p.winfo_reqwidth() - gap
        y = self.winfo_screenheight() - p.winfo_reqheight() - int(48 * self.scale) - gap
        p.geometry(f"+{x}+{max(0, y)}")

    def hide(self):
        """Out of sight completely, unless there is no icon to bring it back."""
        if self.tray.working:
            self.withdraw()
        else:
            self.iconify()

    def minimized(self, event):
        if event.widget is self and self.tray.working and self.state() == "iconic":
            self.after_idle(self.withdraw)

    def destroy(self):
        self.after_cancel(self.next_tick) if hasattr(self, "next_tick") else None
        self.tray.stop()
        super().destroy()

    def show(self, page=None):
        self.deiconify()
        self.lift()
        if page:
            self.go(page)

    # ----- customer email -----

    def check_mail(self):
        if self.mail_busy or not self.data["mail_accounts"]:
            return
        self.mail_busy, self.mail_text = True, "Checking for email..."
        self.refresh_inbox()
        accounts = [dict(a) for a in self.data["mail_accounts"]]

        def one(account):
            try:
                return account["address"], mail.load(account)
            except mail.Problem as e:
                return account["address"], str(e)
            except Exception as e:  # one strange account must not stop the other
                return account["address"], f"{account['address']} could not be read ({type(e).__name__})."

        def run():
            with ThreadPoolExecutor(4) as pool:
                self.inbox.put(("mail", list(pool.map(one, accounts))))
        threading.Thread(target=run, daemon=True).start()

    def mail_checked(self, answers, now):
        self.mail_busy, self.mail_next = False, now + timedelta(minutes=10)
        fresh, trouble = [], []
        for address, answer in answers:
            account = next((a for a in self.data["mail_accounts"] if a["address"] == address), None)
            if not account:  # removed meanwhile
                continue
            if isinstance(answer, str):
                trouble.append(answer)
                continue
            found, box, newest = answer
            if box == account["box"]:
                fresh += [m for m in found if m["uid"] > account["newest"] and not m["seen"]]
                newest = max(newest, account["newest"])
            account["box"], account["newest"] = box, newest
            self.mails = {k: m for k, m in self.mails.items() if m["account"] != address or k == self.reading}
            self.mails.update({m["key"]: m for m in found})
        self.store()
        self.mail_text = "  ".join(trouble) or f"Checked at {core.show_time(now.strftime('%H:%M'))}. Click an email to read it and draft a reply."
        self.refresh_inbox()
        if fresh:
            one = fresh[0]
            title = f"New email from {one['name'][:60]}" if len(fresh) == 1 else f"{len(fresh)} new emails"
            text = one["subject"][:120] if len(fresh) == 1 else ", ".join(dict.fromkeys(m["name"][:40] for m in fresh[:5]))
            Popup(self, title, text, [("Read it" if len(fresh) == 1 else "See them", lambda: self.see_mail(one["key"] if len(fresh) == 1 else None)),
                                      ("Later", None)])
            self.chime()

    def see_mail(self, key):
        self.close_mail()
        self.show("inbox")
        if key in self.mails:
            self.read_mail(key)

    def open_mail(self):
        chosen = self.mail_table.selection()
        if chosen:
            self.read_mail(chosen[0])

    def keep_reply(self):
        """Remember what was typed for this email while the app is open."""
        if self.reading:
            self.replies[self.reading] = (self.reply_note.get(), self.reply.get("1.0", "end").strip())

    def read_mail(self, key):
        self.keep_reply()
        m, self.reading = self.mails[key], key
        self.mail_title["text"] = m["subject"]
        self.mail_from["text"] = (f"From {m['name']} ({m['address']}) to {m['account']}, "
                                  f"{m['when'].strftime('%b %d')} at {core.show_time(m['when'].strftime('%H:%M'))}"
                                  + (f". Your reply will go to a different address: {m['reply_to']}" if m["reply_to"].lower() != m["address"].lower() else "")
                                  + (". Attached: " + ", ".join(m["files"]) + " (open in Gmail)" if m["files"] else ""))
        self.mail_words.configure(state="normal")
        self.mail_words.delete("1.0", "end")
        self.mail_words.insert("1.0", m["text"])
        self.mail_words.configure(state="disabled")
        note, reply = self.replies.get(key, ("", ""))
        self.reply_note.delete(0, "end")
        self.reply_note.insert(0, note)
        self.write_reply(reply)
        self.reply_status["text"] = "" if reply else "Add a note if you like, then press Draft reply. Or type your own reply."
        self.sign_in_button.pack_forget()
        self.reply_buttons()
        self.mail_list.pack_forget()
        self.mail_view.pack(fill="both", expand=True)

    def close_mail(self):
        self.keep_reply()
        self.reading = None
        self.mail_view.pack_forget()
        self.mail_list.pack(fill="both", expand=True)
        self.refresh_inbox()

    def write_reply(self, text):
        self.reply.delete("1.0", "end")
        self.reply.insert("1.0", text)

    def reply_buttons(self):
        busy = self.reading in self.writing
        self.reply_button["state"] = self.save_reply_button["state"] = "disabled" if busy else "normal"

    def in_background(self, key, what, job):
        self.writing.add(key)
        self.reply_buttons()

        def run():
            try:
                answer = job()
            except (mail.Problem, writer.Problem) as e:
                answer = e
            except Exception as e:  # never leave the buttons stuck
                answer = mail.Problem(f"That did not work ({type(e).__name__}).")
            self.inbox.put(("reply", (key, what, answer)))
        threading.Thread(target=run, daemon=True).start()

    def draft_reply(self):
        key = self.reading
        if not key or key in self.writing:
            return
        if self.reply.get("1.0", "end").strip() and not messagebox.askyesno(
                "Write a new reply", "Replace the reply in the box with a new one?", parent=self):
            return
        m, note, facts = self.mails[key], self.reply_note.get(), self.data["business_facts"]
        self.reply_status["text"] = "Claude is writing..."
        self.sign_in_button.pack_forget()
        self.in_background(key, "draft", lambda: writer.write(m, note, facts))

    def save_reply(self):
        key, text = self.reading, self.reply.get("1.0", "end").strip()
        if not key or key in self.writing:
            return
        if not text:
            self.reply_status["text"] = "There is no reply to save yet."
            return
        m = self.mails[key]
        account = next((dict(a) for a in self.data["mail_accounts"] if a["address"] == m["account"]), None)
        if account:
            self.reply_status["text"] = "Saving..."
            self.in_background(key, "save", lambda: mail.save_draft(account, m, text))

    def reply_ready(self, key, what, answer):
        self.writing.discard(key)
        note = self.replies.get(key, ("", ""))[0]
        if what == "draft" and isinstance(answer, str) and key != self.reading:
            self.replies[key] = (note, answer)  # another email is open, so keep it for later
        if key != self.reading:
            if isinstance(answer, Exception):  # say so on the list, as that email is no longer open
                self.mail_text = f"{'Saving' if what == 'save' else 'Writing'} a reply did not work: {answer}"
                self.refresh_inbox()
            return
        self.reply_buttons()
        if isinstance(answer, Exception):
            self.reply_status["text"] = str(answer)
            if isinstance(answer, writer.SignedOut):
                self.sign_in_button.pack(side="left", padx=(0, 8), before=self.reply_status)
        elif what == "draft":
            self.write_reply(answer)
            self.reply_status["text"] = "Check it, fill in any [gaps], then press Save to Drafts."
        else:
            self.reply_status["text"] = f"Saved in the Drafts of {self.mails[key]['account']}. Open Gmail to check and send it."

    def copy_reply(self):
        text = self.reply.get("1.0", "end").strip()
        if text:
            self.copy(text)
        self.reply_status["text"] = "Copied." if text else "There is no reply to copy yet."

    def sign_in(self):
        try:
            writer.sign_in()
            self.reply_status["text"] = "Finish signing in with your browser, then press Draft reply again."
        except writer.Problem as e:
            self.reply_status["text"] = str(e)

    # ----- searching -----

    def say_today(self, text):
        self.today_text = text
        if self.current is None:
            self.open_today()
        else:
            self.refresh_searches()

    def see_today(self):
        self.open_today()
        self.show("search")

    def search(self):
        if self.searching:
            return
        self.searching = True
        self.search_button["state"] = "disabled"
        self.say_today("Checking your daily searches...")
        items = [core.with_mine(i, self.data["my_sites"]) for i in self.data["items"] if i.get("daily", True)]
        urls = [w["url"] for w in self.data["watches"]]
        threading.Thread(target=lambda: self.inbox.put(("found", (core.search_all(items), watch.read_all(urls)))),
                         daemon=True).start()

    def search_finished(self, results, now, watched=None):
        self.searching = False
        self.search_button["state"] = "normal"
        failed = sorted({core.split_site(s)[1].split("/")[2] for _, s, _, err in results if err})
        clock = core.show_time(now.strftime("%H:%M"))
        reached = self.watches_checked(watched or {}, now) and bool(watched)
        if (results or watched) and all(err for *_, err in results) and not reached:
            self.retry_at = now + timedelta(minutes=30)
            text = f"No web page could be reached at {clock}. Check the internet connection."
            if core.search_due(self.data, now):
                text += " It will try again in 30 minutes."
            self.say_today(text)
            return
        # An item may have been renamed or deleted while the search was running.
        names = {i["name"] for i in self.data["items"] if i.get("daily", True)}
        new, cheaper = core.merge(self.data, [r for r in results if r[0]["name"] in names],
                                  now.date().isoformat())
        self.data["last_search"] = now.date().isoformat()
        self.store()
        text = f"Checked today at {clock}: {new} new, {cheaper} cheaper."
        if failed:
            text += "  Could not read: " + ", ".join(failed)
        self.say_today(text)
        if new or cheaper:
            Popup(self, "Today's search is ready", f"{new} new, {cheaper} cheaper.",
                  [("See them", lambda: self.see_today()), ("Later", None)])

    # ----- only one copy at a time -----

    def listen(self, server):
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            asked = b""
            try:  # a caller that hangs up early must not stop the listening
                with conn:
                    conn.settimeout(2)
                    conn.sendall(HELLO + b"|" + VERSION.encode())
                    asked = conn.recv(16)
            except OSError:
                pass
            self.inbox.put(("quit" if asked == b"quit" else "show", None))


def startup_link():
    return os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs\Startup", "My Assistant.lnk")


def make_link(path, options=""):
    """Create a Windows shortcut that opens this app without a console window."""
    python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    env = dict(os.environ, LINK=path, TARGET=python, SCRIPT=os.path.abspath(__file__), FOLDER=HERE, ICON=ICON,
               OPTIONS=options)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$ErrorActionPreference='Stop';"
                    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK);"
                    "$s.TargetPath=$env:TARGET;$s.Arguments='\"'+$env:SCRIPT+'\"'+$env:OPTIONS;"
                    "$s.WorkingDirectory=$env:FOLDER;$s.IconLocation=$env:ICON+',0';"
                    "$s.Description='Reminders and shopping searches';$s.Save()"],
                   env=env, check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)


def ask_open_copy():
    """Return None if no copy is open, "ok" if one is and has been dealt with, or "stuck"."""
    for _ in range(6):  # a copy that is still starting may be slow to answer
        try:
            c = socket.create_connection(("127.0.0.1", PORT), timeout=1)
        except OSError:
            return None
        try:
            with c:
                c.settimeout(2)
                name, _, version = c.recv(64).partition(b"|")
                if name != HELLO:
                    continue
                if not version or version == VERSION.encode():
                    return "ok"
                c.sendall(b"quit")  # an older version: ask it to close, then take over
        except OSError:
            continue
        for _ in range(50):
            time.sleep(0.2)
            try:
                socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
            except OSError:
                return None
        return "stuck"
    return "stuck"


def already_running():
    """Never leave two copies running, because every alert would come twice."""
    answer = ask_open_copy()
    if answer != "stuck":
        return answer == "ok"
    root = tk.Tk()
    root.withdraw()
    again = messagebox.askyesno("My Assistant", "Another copy seems to be open but is not answering.\n\n"
                                "To close it, right-click the bell by the clock and choose Quit. "
                                "Then open My Assistant again.\n\nOpen this copy anyway?")
    root.destroy()
    return not again


def main():
    if "--desktop-shortcut" in sys.argv:
        make_link(os.path.join(os.path.dirname(HERE), "My Assistant.lnk"))
        return
    if already_running():
        return
    try:
        os.makedirs(os.path.dirname(DATA), exist_ok=True)
    except OSError:
        pass  # saving will explain the problem
    server = socket.socket()
    try:
        server.bind(("127.0.0.1", PORT))
        server.listen()
    except OSError:
        server = None
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        # Its own taskbar button and icon, instead of Python's.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MyAssistant.App")
    except (AttributeError, OSError):
        pass
    App(server, hidden="--hidden" in sys.argv).mainloop()


if __name__ == "__main__":
    main()
