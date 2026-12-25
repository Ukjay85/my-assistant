"use strict";
// ----- talking to the app -----
const waiting = {}; let count = 0;
async function ask(what, args = {}) {
  let r;
  if (window.Phone) r = await new Promise(done => { waiting[++count] = done; Phone.call(count, what, JSON.stringify(args)); });
  else r = await (await fetch("/call", { method: "POST", body: JSON.stringify({ what, args }) })).json();
  if (!r.ok) throw new Error(r.error);
  return r.value;
}
let S = null, page = "tasks", search = { name: null, rows: null, text: "" }, busy = "", about = null, draft = "", filled = "", picked = null, watchText = "";
const act = (what, text = "", subject = "") => ask("act", { what, text, subject }).then(t => t && toast(t)).catch(e => toast(e.message));
/** Do something, then show the new state. */
async function run(what, args) {
  try { const v = await ask(what, args); await refresh(); return v ?? true; }
  catch (e) { toast(e.message); return null; }
}
async function refresh() { S = await ask("state"); draw(); }

// ----- building the screen -----
function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k in e ? e[k] = v : e.setAttribute(k, v);
  e.append(...kids.flat().filter(k => k !== null && k !== undefined && k !== false && k !== ""));
  return e;
}
const btn = (text, onclick, kind = "") => el("button", { type: "button", className: "btn " + kind, onclick }, text);
const soft = (text, more = "") => el("p", { className: "soft " + more }, text);
const money = v => v == null ? "" : "$" + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const head = (title, text, extra) => el("div", { className: "head" }, el("div", {}, el("h1", {}, title), el("p", { className: "about" }, text)), extra);
let toastTimer;
function toast(text) {
  const t = document.getElementById("toast");
  t.textContent = text; t.classList.add("on");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("on"), Math.max(3500, text.length * 60));
}
/** A full-screen form. save returns true to close it. */
function sheet(title, parts, save, saveText = "Save") {
  const error = el("p", { className: "bad", role: "alert" });
  const main = save && btn(saveText, async () => {
    main.disabled = true; error.textContent = "";
    try { await save(); close(); await refresh(); } catch (e) { error.textContent = e.message; error.scrollIntoView(); }
    main.disabled = false;
  }, "main");
  const box = el("div", { className: "sheet", role: "dialog", "aria-label": title }, el("div", {}, el("h1", {}, title), parts, error),
    el("footer", {}, btn(save ? "Cancel" : "Done", () => close()), main));
  const close = () => { box.remove(); };
  box.close = close;
  document.body.append(box);
  return box;
}
function confirmSheet(title, text, yes, then) { sheet(title, [el("p", {}, text)], then, yes); }
const field = (text, input, hint) => el("label", {}, text, input, hint && el("span", { className: "soft" }, hint));

// ----- tasks -----
function tasksPage() {
  const warn = !S.phone.notify ? el("div", { className: "banner" }, el("p", {}, "Reminders cannot appear until you allow notifications."), btn("Allow notifications", () => act("notify"), "main"))
    : !S.phone.battery && S.tasks.length ? el("div", { className: "banner" }, el("p", {}, "Your phone may delay reminders to save battery. To keep them on time, find My Assistant in the list and choose Don't optimize or Unrestricted."), btn("Open battery settings", () => act("battery"))) : null;
  const cards = S.tasks.map(t => el("section", { className: "card" + (t.faded ? " faded" : "") }, el("h2", {}, t.name), el("p", { className: "note" }, t.note), soft(t.detail),
    el("div", { className: "row" },
      t.can_finish && btn("Done for today", () => run("done", { id: t.id }), "main"),
      t.done && el("button", { type: "button", className: "btn main", disabled: true }, "Done for today"),  // stays put, so a double tap cannot undo it
      btn("Change", () => taskSheet(t)), btn(t.on ? "Turn off" : "Turn on", () => run("toggle", { id: t.id })),
      btn("Delete", () => confirmSheet("Delete task", `Delete "${t.name}"?`, "Delete", () => ask("delete_task", { id: t.id }))),
      t.done && btn("Remind me again today", () => run("undo_done", { id: t.id })))));
  return [head("Tasks", "Your reminders."), warn, btn("+  Add task", () => taskSheet(), "main big wide"), cards.length ? cards : soft("No tasks yet. Tap Add task to make your first one.")];
}
const EVERY = [[0, "Just once"], [5, "Every 5 minutes"], [10, "Every 10 minutes"], [15, "Every 15 minutes"], [30, "Every 30 minutes"], [60, "Every hour"], [120, "Every 2 hours"], [240, "Every 4 hours"], [-1, "Other..."]];
function taskSheet(t) {
  const v = t || { name: "", every: 15, start: "09:00", end: "17:00", days: [0, 1, 2, 3, 4, 5, 6], date: null };
  const name = el("input", { value: v.name, placeholder: "What to remind you about" });
  const listed = EVERY.some(e => e[0] === v.every);
  const every = el("select", {}, EVERY.map(([n, text]) => el("option", { value: n, selected: n === (listed ? v.every : -1) }, text)));
  const other = el("input", { type: "number", min: 1, max: 1440, value: listed ? "" : v.every, inputMode: "numeric" });
  const start = el("input", { type: "time", value: v.start }), end = el("input", { type: "time", value: v.end });
  const date = el("input", { type: "date", value: v.date || "" });
  const days = new Set(v.days);
  const dayRow = el("div", { className: "days" }, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d, i) => {
    const b = el("button", { type: "button", className: "day" + (days.has(i) ? " on" : ""), "aria-pressed": days.has(i) }, d);
    b.onclick = () => { days.has(i) ? days.delete(i) : days.add(i); b.classList.toggle("on", days.has(i)); b.setAttribute("aria-pressed", days.has(i)); };
    return b;
  }));
  const otherField = field("Minutes between reminders", other), endField = field("Stop time", end), dayField = el("div", {}, el("label", {}, "Days"), dayRow);
  const show = () => { otherField.hidden = every.value !== "-1"; endField.hidden = every.value === "0"; dayField.hidden = !!date.value; };
  every.onchange = date.onchange = show; show();
  sheet(t ? "Change task" : "New task", [field("Task", name), field("Remind me", every), otherField, el("div", { className: "two" }, field("Start time", start), endField), dayField,
    field("Or one date", date, "Optional. This is used instead of the days."), date.value ? btn("Use days instead", () => { date.value = ""; show(); }, "quiet") : null],
    () => ask("save_task", { id: t ? t.id : null, name: name.value, every: every.value === "-1" ? (other.value === "" ? null : +other.value) : +every.value, start: start.value, end: end.value, days: [...days].sort(), date: date.value || null }));
  if (!t) name.focus();
}

// ----- search -----
function searchPage() {
  const now = search.name === null, item = S.items.find(i => i.name === search.name);
  const box = el("input", { type: "search", placeholder: "What do you want to buy?", enterKeyHint: "search", "aria-label": "What do you want to buy?", value: typed });
  box.oninput = () => typed = box.value;
  const go = () => { if (box.value.trim()) { box.blur(); typed = ""; lookUp(box.value); } else toast("Type what you want to buy first."); };
  box.onkeydown = e => { if (e.key === "Enter") go(); };
  const list = now ? S.today : search, rows = list.rows || [];
  const chip = (text, on, onclick) => el("button", { type: "button", className: "chip" + (on ? " on" : ""), "aria-pressed": on, onclick }, text);
  return [head("Search", "Tap a past search to run it again.", btn("\u2605 My sites" + (S.my_sites.length ? ` (${S.my_sites.length})` : ""), sitesSheet)),
    el("div", { className: "find" }, box, btn("Search", go, "main")),
    el("div", { className: "chips" }, chip("Today's finds" + (S.today.rows.length ? ` (${S.today.rows.length})` : ""), now, () => { search = { name: null }; draw(); }),
      S.items.map(i => chip(i.name, i.name === search.name, () => lookUp(i.name)))),
    item && el("label", { className: "check" }, el("input", { type: "checkbox", checked: item.daily, onchange: e => run("daily_item", { name: item.name, on: e.target.checked }) }), "Check every day and tell me what's new"),
    el("div", { className: "row" }, now ? btn(S.checking ? "Checking..." : "Check all daily searches now", async () => { S.checking = true; S.today.text = "Checking your daily searches..."; draw(); await run("check"); if (S.checking) refresh(); })
      : [btn("Edit", () => itemSheet(item)), btn("Remove", () => confirmSheet("Remove search", `Remove "${search.name}"?`, "Remove", async () => { await ask("delete_item", { name: search.name }); search = { name: null }; })),
        btn("Google it", () => act("open", "https://www.google.com/search?udm=28&q=" + encodeURIComponent(search.name)))]),
    soft(busy || list.text || "", "status"), rows.map(offer)];
}
let typed = "";
async function lookUp(name) {
  search = { name: name.trim().replace(/\s+/g, " "), rows: [], text: "" }; busy = `Searching for "${search.name}"...`; draw();
  const mine = search;
  let r = null;
  try { r = await ask("search", { name }); } catch (e) { r = { name: search.name, rows: [], text: e.message }; }
  if (search !== mine) return;  // another button was tapped meanwhile
  search = r; busy = "";
  await refresh();
}
function offer(o) {
  const total = o.total != null;
  return el("button", { type: "button", className: "offer", onclick: () => offerSheet(o) },
    el("span", { className: "top" }, el("span", {}, o.title), el("span", { className: "price" }, total ? money(o.total) : o.price == null ? "See page" : money(o.price))),
    el("span", { className: "soft" }, (o.mine ? "\u2605 " : "") + o.shop, total ? `  \u00b7  ${o.shipping ? money(o.shipping) + " shipping included" : "Free shipping"}` : "", o.per_pound ? `  \u00b7  ${money(o.per_pound)} a pound` : "", o.note ? "  \u00b7  " : "", o.note ? el("span", { className: "new" }, o.note) : ""));
}
function offerSheet(o) {
  const s = sheet(o.title, [el("p", {}, (o.price == null ? "Price on the page" : money(o.price)) + " at " + o.shop), el("div", { className: "row" },
    btn("Open page", () => act("open", o.url), "main wide"),
    btn("Message shop", () => { s.close(); setAbout({ product: o.title, price: money(o.price), shop: o.shop, link: o.url }); go("messages"); }, "wide"),
    btn("Watch the price", async () => { s.close(); go("watch"); addWatch(o.url, ""); }, "wide"))]);
}
function itemSheet(i) {
  if (!i) return;
  const f = { name: el("input", { value: i.name }), max_price: el("input", { value: i.max_price ?? "", inputMode: "decimal" }), phrases: el("input", { value: i.phrases.join(", ") }), skip: el("input", { value: i.skip.join(", ") }), sites: el("textarea", { value: i.sites.join("\n"), rows: 8 }) };
  sheet("Edit search", [field("Name", f.name), field("Highest price", f.max_price, "Optional."), field("Search words", f.phrases, "Separate with commas. Leave empty to search for the name."), field("Skip if it says", f.skip, "Separate with commas."), field("Shops", f.sites, "One per line, such as woodcraft.com.")],
    async () => { const name = await ask("save_item", { old: i.name, ...Object.fromEntries(Object.entries(f).map(([k, e]) => [k, e.value])) }); search = { name, rows: search.rows, text: search.text }; });
}
function sitesSheet() {
  const box = el("input", { placeholder: "interstateplastics.com", inputMode: "url", autocapitalize: "none", "aria-label": "Site address" }), note = soft("Type a shop's address and tap Add site."), list = el("div");
  const add = btn("Add site", async () => {
    add.disabled = true; note.textContent = "Trying a search there. This can take a few seconds...";
    try { note.textContent = await ask("add_site", { site: box.value, phrase: search.name || (S.items[0] || {}).name || "" }); box.value = ""; await refresh(); } catch (e) { note.textContent = e.message; }
    add.disabled = false; show();
  }, "main");
  const show = () => list.replaceChildren(...S.my_sites.map(s => el("div", { className: "card head" }, el("span", {}, "\u2605  " + s.replace(/^www\./, "")), btn("Remove", async () => { await run("remove_site", { site: s }); show(); }))));
  show();
  sheet("My sites", [el("p", {}, "These sites are included in every search and marked with a star, so you can compare."), el("div", { className: "find" }, box, add), note, list]);
}

// ----- messages -----
const fill = text => text.replace(/\{(product|price|link|shop)\}/g, (_, w) => (about && about[w]) || `[${w}]`);
function setAbout(a) { const m = S.messages.find(m => m.name === picked); about = a; if (m && (!draft.trim() || draft === filled)) draft = filled = fill(m.text); }
function pick(m) { const use = () => { picked = m.name; draft = filled = fill(m.text); }; if (draft.trim() && draft !== filled) confirmSheet("Replace your message", "Replace what you typed with this saved message?", "Replace", use); else { use(); draw(); } }
function messagesPage() {
  const box = el("textarea", { rows: 11, value: draft, placeholder: "Type a message, or a rough note for Claude", "aria-label": "Message", oninput: e => draft = e.target.value }), saved = S.messages.find(m => m.name === picked);
  const need = f => () => draft.trim() ? f(draft.trim()) : toast("Type a message or a rough note first.");
  const request = note => ["Please write a short, friendly, clear message for me to send. Keep to the facts I give you, and leave a [gap] for anything missing. Reply with only the message.", "", "My rough note:", note,
    ...(about ? ["", "It is about this product:", ...["product", "price", "shop", "link"].filter(w => about[w]).map(w => w[0].toUpperCase() + w.slice(1) + ": " + about[w])] : [])].join("\n");
  return [head("Messages", "Tap a saved message, or type a rough note for Claude."), el("div", { className: "chips" }, S.messages.map(m => el("button", { type: "button", className: "chip" + (m.name === picked ? " on" : ""), onclick: () => pick(m) }, m.name))),
    about ? el("div", { className: "head" }, soft(`About: ${about.product}, ${about.price || "no price"}, from ${about.shop}`), btn("Clear", () => { setAbout(null); draw(); })) : soft("To fill in a product's details, tap it on the Search page, then Message shop."),
    box, el("div", { style: "margin:12px 0 8px" }, btn("Send to Claude", need(t => act("claude", request(t))), "main wide")), el("div", { className: "row grow" }, btn("Copy", need(t => act("copy", t))), btn("Email", need(t => act("email", t, about ? "Question about " + about.product : ""))), btn("Share", need(t => act("share", t)))),
    el("div", { className: "row", style: "margin-top:8px" }, btn("Save as button", () => messageSheet(null, saved && draft === filled ? saved.text : draft), "quiet"), saved && btn("Edit saved", () => messageSheet(saved), "quiet"),
      saved && btn("Remove", () => confirmSheet("Remove message", `Remove the saved message "${saved.name}"?`, "Remove", async () => { await ask("delete_message", { name: saved.name }); picked = null; }), "quiet"))];
}
function messageSheet(m, text) {
  const name = el("input", { value: m ? m.name : "" }), words = el("textarea", { rows: 10, value: m ? m.text : text });
  sheet(m ? "Edit saved message" : "Save a message", [field("Button name", name), field("Message", words, "{product}, {price}, {shop} and {link} are filled in from the search result you choose.")],
    async () => { await ask("save_message", { old: m ? m.name : null, name: name.value, text: words.value }); picked = name.value.trim().replace(/\s+/g, " "); draft = filled = fill(words.value.trim()); });
}

// ----- inbox -----
let mailBusy = false; const replies = {};
async function checkMail(quiet) {
  if (mailBusy) return;
  mailBusy = true; S.mail.checking = true; S.mail.stale = false; S.mail.text = "Checking for email..."; draw();
  try { await ask("check_mail"); } catch (e) { if (!quiet) toast(e.message); }
  mailBusy = false; await refresh();
}
function inboxPage() {
  const M = S.mail;
  if (M.stale && !mailBusy) setTimeout(() => checkMail(true), 0);  // emails are not kept when the app closes
  return [head("Inbox", "Customer emails. Replies are saved as drafts for you to send."),
    el("div", { className: "row", style: "margin-bottom:10px" }, btn("Accounts", accountsSheet), btn("My business facts", factsSheet), M.accounts.length > 0 && btn(M.checking ? "Checking..." : "Check now", () => checkMail())),
    soft(M.text, "status"),
    M.rows.map(m => el("button", { type: "button", className: "offer" + (m.seen ? "" : " unread"), onclick: () => mailSheet(m.key) },
      el("span", { className: "top" }, el("span", { className: "who" }, m.name), el("span", { className: "soft" }, m.when)), el("span", { className: "subject" }, m.subject), el("span", { className: "soft" }, "To " + m.account)))];
}
async function mailSheet(key) {
  let m;
  try { m = await ask("read_mail", { key }); } catch (e) { toast(e.message); return; }
  const kept = replies[key] || (replies[key] = { note: "", text: "" });
  const note = el("input", { value: kept.note, placeholder: "Such as: yes, ships Friday, $45", oninput: e => kept.note = e.target.value });
  const reply = el("textarea", { rows: 9, value: kept.text, placeholder: "The reply goes here. You can also type your own.", oninput: e => kept.text = e.target.value });
  const status = el("p", { className: "soft status", role: "status" }), say = t => { status.textContent = t || ""; };
  const put = t => { reply.value = kept.text = t; say("Check it, fill in any [gaps], then tap Save to Drafts."); };
  const working = async (b, f) => { b.disabled = true; try { await f(); } catch (e) { say(e.message); } b.disabled = false; };
  const claude = btn("Reply with Claude", () => working(claude, async () => {
    say("Send the message in Claude, press and hold its reply and choose Copy, then come back here and tap Paste reply.");
    const t = await ask("claude_mail", { key, note: note.value }); if (t) say(t);
  }), "main wide");
  const paste = btn("Paste reply", () => working(paste, async () => {
    const t = await ask("paste");
    if (reply.value.trim() && reply.value.trim() !== t) confirmSheet("Replace the reply", "Replace the reply in the box with what you copied?", "Replace", async () => put(t)); else put(t);
  }));
  const save = btn("Save to Drafts", () => working(save, async () => { say("Saving..."); say(await ask("save_draft", { key, text: reply.value })); }), "main");
  sheet(m.subject, [soft(m.from), el("div", { className: "mail" }, m.text), field("Your note for Claude", note, "Optional."), el("div", { style: "margin:12px 0 4px" }, claude),
    field("Reply", reply), el("div", { className: "row grow", style: "margin-top:8px" }, paste, save), status]);
}
function accountsSheet() {
  const address = el("input", { placeholder: "you@gmail.com", inputMode: "email", autocapitalize: "none", autocomplete: "off" }), secret = el("input", { type: "password", autocomplete: "off", placeholder: "16 letters" }),
    label = el("input", { placeholder: "Such as Customers", autocapitalize: "none", autocomplete: "off" });
  const note = soft("The app password is kept locked on this phone. The app can read email and save drafts. It never sends, deletes or marks anything."), list = el("div", { style: "margin-top:12px" });
  const add = btn("Add account", async () => {
    add.disabled = true; note.textContent = "Connecting to Gmail...";
    try { note.textContent = await ask("add_account", { address: address.value, secret: secret.value, label: label.value }); address.value = secret.value = label.value = ""; await refresh(); } catch (e) { note.textContent = e.message; }
    add.disabled = false; show();
  }, "main wide");
  const show = () => list.replaceChildren(...S.mail.accounts.map(a => el("div", { className: "card head" }, el("span", {}, a.address + (a.label ? "  \u00b7  " + a.label : "")), btn("Remove", async () => { await run("remove_account", { address: a.address }); show(); }))));
  show();
  sheet("Email accounts", [el("p", {}, "Each Gmail account needs an app password: a separate 16-letter password you make in your Google account. It is not your normal password."),
    btn("Make an app password", () => act("open", "https://myaccount.google.com/apppasswords")), field("Gmail address", address), field("App password", secret), field("Only show this Gmail label", label, "Optional."),
    el("div", { style: "margin:14px 0 8px" }, add), note, list]);
}
function factsSheet() {
  const words = el("textarea", { rows: 12, value: S.mail.facts, placeholder: "Your name, prices, shipping times, return policy" });
  sheet("My business facts", [el("p", {}, "Claude uses these when it writes a reply. Leave out anything a customer should not hear."), words], () => ask("save_facts", { text: words.value }));
}

// ----- watch a product -----
let link = "", target = "";
async function addWatch(url, price) {
  watchText = "Reading that page..."; draw();
  try { watchText = await ask("add_watch", { url, target: price }); link = target = ""; } catch (e) { watchText = e.message; }
  await refresh();
}
function watchPage() {
  const a = el("input", { value: link, placeholder: "Paste the product's link", inputMode: "url", "aria-label": "Product link", oninput: e => link = e.target.value }), b = el("input", { value: target, placeholder: "Target price (optional)", inputMode: "decimal", "aria-label": "Target price", oninput: e => target = e.target.value });
  return [head("Watch a product", "Get an alert when its price drops. Checked once a day."), a, el("div", { className: "find", style: "margin-top:8px" }, b, btn("Watch", () => addWatch(a.value, b.value), "main")), soft(watchText || "If it comes in sizes, pick yours on the shop's page before copying the link."),
    S.watches.length > 0 && btn("Check all now", async () => { watchText = "Checking..."; draw(); const t = await run("check_watches"); watchText = t || ""; draw(); }), el("div", { style: "height:12px" }),
    S.watches.map(w => el("section", { className: "card" + (w.error ? " faded" : "") }, el("h2", {}, w.title), el("p", { className: "note" }, w.price + (w.note ? "  \u00b7  " + w.note : "")), soft(w.detail), w.error && el("p", { className: "bad" }, "Last check did not work: " + w.error),
      el("div", { className: "row" }, btn("Open page", () => act("open", w.url), "main"), btn("Change target", () => { const t = el("input", { value: w.target ?? "", inputMode: "decimal" }); sheet("Target price", [el("p", {}, w.title), field("Target price", t, `The price now is ${w.price}. Leave empty for any discount.`)], () => ask("target", { url: w.url, target: t.value })); }),
        btn("Stop watching", () => confirmSheet("Stop watching", `Stop watching "${w.title}"?`, "Stop", () => ask("delete_watch", { url: w.url }))))))];
}

// ----- settings -----
function settingsPage() {
  const time = el("input", { type: "time", value: S.search_time, "aria-label": "Daily check time", onchange: e => e.target.value && run("search_time", { time: e.target.value }) });
  const key = el("input", { type: "password", autocomplete: "off", placeholder: S.key ? "A key is saved" : "Paste your key", "aria-label": "SerpApi key" });
  const part = (title, text, ...kids) => el("section", { className: "card" }, el("h2", {}, title), soft(text), kids);
  return [head("Settings", ""), part("Daily check", "Daily searches and watched products are checked once a day, around this time. Your phone may run it a little later to save battery.", time),
    part("Reminder sound", "Choose the sound, or turn it off, in your phone's own settings.", btn("Choose sound", () => act("sound"))),
    part("Reminders on time", S.phone.battery ? "Your phone is set to let reminders through." : "Your phone may delay reminders to save battery. Find My Assistant in the list and choose Don't optimize or Unrestricted.", !S.phone.battery && btn("Open battery settings", () => act("battery"))),
    part("SerpApi key", "Optional. With a free key, Search compares the whole web and includes shipping.", key, el("div", { className: "row", style: "margin-top:8px" }, btn("Save key", async () => { const t = key.value.trim() ? await run("save_key", { key: key.value }) : toast("Paste your key first."); if (t) toast(t); }, "main"),
      btn("Get a free key", () => act("open", "https://serpapi.com/users/sign_up")), S.key && btn("Remove key", async () => { const t = await run("save_key", { key: "" }); if (t) toast(t); }))),
    soft("Tasks and searches on this phone are separate from the ones on your computer.")];
}

// ----- pages -----
const PAGES = { tasks: ["Tasks", tasksPage, "M4 4h16v16H4zM8 12l3 3 5-6"], search: ["Search", searchPage, "M10.5 4a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13zM15.5 15.5 20 20"], messages: ["Messages", messagesPage, "M4 5h16v11H11l-5 4v-4H4z"], inbox: ["Inbox", inboxPage, "M3 6h18v12H3zM3 7l9 6 9-6"], watch: ["Watch", watchPage, "M2 12c5-8 15-8 20 0-5 8-15 8-20 0zM12 9.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5z"], settings: ["Settings", settingsPage, "M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4"] };
let drawn = "";
function draw() {
  if (!S) return;
  const main = document.getElementById("page"), top = drawn === page ? main.scrollTop : 0, chips = main.querySelector(".chips"), side = drawn === page && chips ? chips.scrollLeft : 0;
  main.replaceChildren(...PAGES[page][1]().flat(Infinity).filter(Boolean));
  main.scrollTop = top; drawn = page;
  if (main.querySelector(".chips")) main.querySelector(".chips").scrollLeft = side;
  document.getElementById("tabs").replaceChildren(...Object.entries(PAGES).map(([k, [name, , path]]) => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS("http://www.w3.org/2000/svg", "path");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); p.setAttribute("d", path); svg.append(p);
    const b = el("button", { type: "button", className: k === page ? "on" : "", onclick: () => go(k) }, svg, name);
    if (k === page) b.setAttribute("aria-current", "page");
    return b;
  }));
}
function go(name) { page = name; draw(); }
/** Called by the phone. */
window.app = {
  reply(id, text) { const done = waiting[id]; delete waiting[id]; if (done) done(JSON.parse(text)); },
  back() { const open = [...document.querySelectorAll(".sheet")].pop(); if (open) { open.close(); return true; } if (page !== "tasks") { go("tasks"); return true; } return false; },
  open(name) { document.querySelectorAll(".sheet").forEach(s => s.close()); if (PAGES[name]) { page = name; if (name === "search") search = { name: null }; } refresh(); },
  refresh() { const a = document.activeElement; if (!a || !["INPUT", "TEXTAREA", "SELECT"].includes(a.tagName) || a.closest(".sheet")) refresh(); }
};
setInterval(() => window.app.refresh(), 30000);
refresh();
