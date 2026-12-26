"use strict";
// The owner's report. Text from emails and bills is always inserted as text, never as HTML.
const $ = (id) => document.getElementById(id);
let headers = { "Content-Type": "application/json" }, view = null, alertView = null, openKey = null, demo = false;

function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  node.append(...kids.filter((x) => x != null && x !== false));
  return node;
}
async function api(path, body) {
  if (typeof offlineApi !== "undefined") return offlineApi(path, body);      // the free online copy has no server
  const r = await fetch(path, { headers, method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.detail || "Something went wrong. Please try again."), { status: r.status, live: data.live });
  return data;
}
const memory = {                                           // some browsers block storage: then the page simply forgets
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* nothing to do */ } },
};
let toastTimer;
function toast(text) {
  $("toast").textContent = text; $("toast").hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $("toast").hidden = true; }, 5000);
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e instanceof TypeError ? "No connection to the app. Check that it is running." : e.message); } };
const copy = (text, done) => guard(async () => {
  if (navigator.clipboard) await navigator.clipboard.writeText(text());
  else {                                                   // a phone on the home Wi-Fi: browsers only offer the newer way on https
    const box = el("textarea", { class: "copybox", "aria-hidden": "true" });
    box.value = text();
    ($("sheet").open ? $("sheet") : document.body).append(box);
    box.select();
    const ok = document.execCommand("copy");
    box.remove();
    if (!ok) throw new Error("This browser did not allow copying. Hold the text to copy it.");
  }
  toast(done);
});
const longDate = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });

// ---------- the sheet: opens only when the owner asks for more ----------
function sheet(title, ...content) {
  const box = $("sheet");
  box.replaceChildren(el("div", { class: "sheet-top" }, el("h3", { id: "sheet-title" }, title), el("button", { class: "plain", onclick: () => box.close() }, "Close")), ...content.filter(Boolean));
  if (!box.open) box.showModal();
  box.scrollTop = 0;
}
$("sheet").addEventListener("click", (e) => { if (e.target === $("sheet")) $("sheet").close(); });

function marked(text, marks, cls) {
  const out = [];
  while (text) {
    const next = marks.map((m) => [text.indexOf(m), m]).filter(([at, m]) => m && at >= 0).sort((a, b) => a[0] - b[0])[0];
    if (!next) { out.push(text); break; }
    if (next[0]) out.push(text.slice(0, next[0]));
    out.push(el("mark", { class: cls }, next[1]));
    text = text.slice(next[0] + next[1].length);
  }
  return out;
}
const wholeEmail = guard(async (shown) => {
  const m = await api("/api/report/email/" + encodeURIComponent(shown.id));
  sheet(m.subject, el("div", { class: "letter" },
    el("dl", {}, el("dt", {}, "From"), el("dd", {}, m.address ? `${m.from}, ${m.address}` : m.from), el("dt", {}, "To"), el("dd", {}, m.to), el("dt", {}, "Date"), el("dd", {}, longDate(m.date))),
    el("div", { class: "body" }, ...marked(m.body, shown.marks, shown.old ? "was" : ""))));
});
const isDate = /^\d{4}-\d{2}-\d{2}$/, PLAIN = new Set(["Paid", "Given back", "Status", "Issued", "From", "To", "Sent to", "Number"]);
const bothBills = guard(async (i) => {
  const [a, b] = await Promise.all(i.compare.map((id) => api("/api/report/bill/" + encodeURIComponent(id))));
  const showSame = i.kind === "refund" || i.kind === "duplicate";      // doubles: mark what matches. Changes: mark what is different.
  const side = (x, y) => el("article", { class: "bill" }, el("h4", {}, x.id), ...x.rows.map(([k, v]) => {
    const same = (y.rows.find((r) => r[0] === k) || [])[1] === v;
    const hit = showSame ? same && !PLAIN.has(k) : !same && ["Bank account", "Price each", "Amount"].includes(k);
    return el("div", { class: hit ? "hit" : "" }, el("small", {}, k), isDate.test(v) ? longDate(v) : v);
  }));
  sheet("Both bills", el("p", { class: "legend" }, showSame ? "Marked lines are the same on both." : "Marked lines are different."), el("div", { class: "pair" }, side(a, b), side(b, a)));
});
function letterSheet(title, letter, legend) {
  const box = el("textarea", { "aria-label": "Message" });
  box.value = letter.body;
  sheet(title, el("div", { class: "letter" }, el("dl", {}, el("dt", {}, "To"), el("dd", {}, letter.to), el("dt", {}, "Subject"), el("dd", {}, letter.subject)), box,
    el("button", { class: "btn main", onclick: copy(() => box.value, "Copied. Paste it into your email.") }, "Copy the message"), el("p", { class: "legend" }, legend)));
}
function othersSheet() {
  sheet(`${view.others.length} other emails`, el("p", { class: "legend" }, "Nothing in them matched our checks. The checks cannot catch everything, so read anything that looks odd."),
    el("div", { class: "others" }, ...view.others.map((m) => el("details", {}, el("summary", {}, el("b", {}, m.from), el("span", {}, m.subject, m.checked ? el("small", {}, m.checked) : null), el("time", {}, m.date)), el("div", { class: "body" }, m.body)))));
}

// ---------- the list ----------
const when = (i) => (i.when.number != null ? `${i.when.number} ${i.when.text}` : i.when.text);
const sum = (i) => (i.amount ? (i.amount_note ? "+" : "") + i.amount : null);
const current = () => view.items.find((i) => i.key === openKey) || null;

function row(i) {
  return el("button", { class: "row" + (i.key === openKey ? " on" : ""), "aria-current": i.key === openKey ? "true" : null, onclick: () => show(i.key) },
    el("span", {}, el("strong", {}, i.who), el("small", {}, i.label)), el("span", {}, sum(i) ? el("strong", {}, sum(i)) : null, el("small", { class: i.late != null && i.late >= 0 ? "late" : "" }, when(i))));
}
const group = (name, n) => el("div", { class: "group" }, el("span", {}, name), el("span", {}, String(n)));
const undoButton = (key, who) => el("button", { "aria-label": `Undo ${who}`, onclick: () => act(key, "undo", {}) }, "Undo");

function drawList() {
  const now = view.items.filter((i) => i.bucket === "now"), later = view.items.filter((i) => i.bucket !== "now"), head = [], tail = [];
  const title = now.length ? `${now.length} ${now.length === 1 ? "thing needs" : "things need"} you` : later.length ? "Nothing needs you today" : "You’re all caught up";
  for (const m of view.money) (m.own_line ? head : tail).push(m);
  const line = (m) => [el("b", {}, m.amount), ` ${m.text}.`];
  const money = el("p", { class: "sum num" }, ...head.flatMap((m, n) => [...(n ? [el("br")] : []), ...line(m)]), ...(head.length && tail.length ? [el("br")] : []), ...tail.flatMap((m, n) => [...(n ? [" "] : []), ...line(m)]));
  if (!view.money.length) money.append(later.length ? "The next ones are below." : "Nothing is waiting for you.");
  const scroll = el("div", { class: "scroll" });
  if (now.length) scroll.append(group("Needs you", now.length), el("div", { class: "rows num" }, ...now.map(row)));
  if (later.length) scroll.append(group("Later", later.length), el("div", { class: "rows num" }, ...later.map(row)));
  if (view.tomorrow.length) scroll.append(group("Back tomorrow", view.tomorrow.length), ...view.tomorrow.map((d) => el("div", { class: "done" }, el("span", {}, el("strong", {}, d.who), d.note ? el("small", {}, d.note) : null), undoButton(d.key, d.who))));
  if (view.done.length) scroll.append(group("Done", view.done.length), ...view.done.map((d) => el("div", { class: "done" }, el("span", {}, el("strong", {}, d.who), el("small", {}, d.note ? `You said: ${d.note}` : d.result)), d.can_undo ? undoButton(d.key, d.who) : null)));
  $("list").replaceChildren(el("h1", { tabindex: "-1" }, title), money, scroll,
    el("button", { class: "quiet", onclick: othersSheet }, el("span", {}, el("b", {}, `${view.others.length} other emails.`), " Nothing matched our checks."), el("span", {}, "Show")));
}

// ---------- the open problem ----------
function message(m, i) {
  const at = m.address && m.sender_mark ? m.address.lastIndexOf(m.sender_mark) : -1;
  const sender = !m.address ? m.from : at < 0 ? m.address : null, isNew = i.new_sender && !m.old;
  return el("article", { class: "msg" }, el("h3", {}, m.label, el("time", {}, m.date)),
    el("p", { class: "from" }, "From ", sender ? el("b", {}, sender) : el("b", {}, m.address.slice(0, at), el("mark", { class: m.old ? "was" : "" }, m.sender_mark)), isNew ? el("span", { class: "new" }, "New sender address") : null),
    m.trick ? el("p", { class: "trick" }, "This email also has text written to trick AI tools. It was ignored.") : null,
    m.picture ? el("p", { class: "trick" }, "Read from a picture. Check the numbers in the original yourself.") : null,
    el("div", { class: "text" }, ...m.paras.map((p) => el("p", {}, ...marked(p, m.marks, m.old ? "was" : "")))),
    m.cut ? el("button", { class: "whole", onclick: () => wholeEmail(m) }, "Read the whole email") : null);
}
function moreMenu(i) {
  const menu = el("div", { class: "menu", hidden: true });
  const more = el("button", { class: "more", "aria-expanded": "false", onclick: () => toggle(menu.hidden) }, "More");
  const toggle = (open) => { menu.hidden = !open; more.setAttribute("aria-expanded", String(open)); if (open) menu.firstChild.focus(); };
  const add = (label, fn) => menu.append(el("button", { onclick: () => { toggle(false); fn(); } }, label));
  if (i.compare) add("See both bills", () => bothBills(i));
  for (const m of i.mails) if (m.id) add(i.mails.filter((x) => x.id).length > 1 ? `Read the whole email, ${m.date}` : "Read the whole email", () => wholeEmail(m));
  if (i.reply) add("Write to them", () => letterSheet("A message to send yourself", i.reply, "Nothing is sent from here."));
  if (i.can_snooze) add("Remind me tomorrow", () => act(i.key, "snooze", {}));
  const box = el("div", { class: "menu-box" }, more, menu);
  box.addEventListener("keydown", (e) => { if (e.key === "Escape" && !menu.hidden) { toggle(false); more.focus(); } });
  box.addEventListener("focusout", (e) => { if (!menu.hidden && !box.contains(e.relatedTarget)) toggle(false); });
  return box;
}
function drawCase() {
  const i = current();
  if (!i) {
    $("case").replaceChildren(el("div", { class: "calm" }, el("h2", { tabindex: "-1" }, view.done.length || view.tomorrow.length ? "That was the last one" : "Nothing is waiting for you"), el("p", {}, "When an email or a bill needs you, it opens here with the line that matters already marked.")));
    return;
  }
  const [a, b] = i.facts, long = Math.max(...i.facts.map((f) => f[1].length)) > 5;
  const tight = i.action.label.length > 22 ? " tight" : "";
  const buttons = [el("button", { class: "btn" + tight, onclick: () => decide(i.second.action, { note: i.second.note }) }, i.second.label), el("button", { class: "btn main" + tight, onclick: () => decide("approve", {}) }, i.action.label)];
  const decide = async (action, extra) => { for (const x of buttons) x.disabled = true; await act(i.key, action, extra); for (const x of buttons) x.disabled = false; };
  const stand = (m) => el("div", { class: "stand" }, el("b", {}, m.from), el("span", {}, m.subject), el("time", {}, m.date));
  $("case").replaceChildren(
    el("div", { class: "file" }, ...view.others.filter((m) => !m.checked).slice(0, 2).map(stand),
      el("div", { class: "alarm" }, el("div", { class: "who" }, el("span", { class: "pill" }, when(i)), el("span", {}, i.who), sum(i) ? el("span", { class: "amt num" }, sum(i)) : null),
        el("h2", { tabindex: "-1" }, i.headline),
        el("div", { class: "swap num" + (long ? " long" : "") }, el("p", { class: "old" }, a[0], el("b", {}, a[1])), el("span", { class: "to", ...(i.sign ? { role: "img", "aria-label": i.sign === "=" ? "is the same as" : "changed to" } : {}) }, i.sign || ""), el("p", {}, b[0], el("b", {}, b[1])),
          el("p", { class: "call" }, el("strong", {}, i.advice[0]), " " + i.advice[1])))),
    el("div", { class: "mail" + (i.mails.length > 1 ? "" : " one"), tabindex: "0", role: "region", "aria-label": "The emails behind it" }, ...i.mails.map((m) => message(m, i))),
    el("div", { class: "decide" }, el("p", {}, el("b", { class: "num" }, sum(i) ? `${i.who}, ${sum(i)}` : i.who), i.bar), moreMenu(i), ...buttons));
}
function draw() {
  drawList(); drawCase();
  const now = view.totals.now;
  $("back").hidden = false;
  $("back").textContent = now ? `‹ ${now} need${now === 1 ? "s" : ""} you` : "‹ Your list";
}
function show(key, focus = true) {
  openKey = key;
  document.body.classList.remove("listing");
  $("notice").hidden = true;
  draw();
  if (innerWidth < 761) scrollTo(0, 0);
  if (focus) $("case").querySelector("h2").focus({ preventScroll: true });
}
$("back").addEventListener("click", () => { document.body.classList.add("listing"); scrollTo(0, 0); $("list").querySelector("h1").focus({ preventScroll: true }); });

// ---------- deciding ----------
const act = guard(async (key, action, extra) => {
  const at = view.items.findIndex((i) => i.key === key), who = (view.items[at] || [...view.done, ...view.tomorrow].find((d) => d.key === key) || {}).who;
  const r = await api("/api/report/act", { key, action, ...extra });
  await load();
  const below = view.items[at], urgent = view.items.find((i) => i.bucket === "now");      // the next one in the list, but never something for later while today's work waits
  const next = action === "undo" ? key : ((below && (below.bucket === "now" || !urgent) ? below : urgent || view.items[0]) || {}).key || null;
  show(next);
  const draft = (view.done.find((d) => d.key === key) || {}).draft;
  $("notice").replaceChildren(el("p", {}, el("b", {}, `${who}.`), " ", r.result),
    draft ? el("button", { onclick: () => letterSheet("Tell them it is done", draft, "Saved as a draft here. Nothing is sent from this app.") }, "See the email for them") : "",
    action === "undo" ? "" : undoButton(key, who));
  $("notice").hidden = false;
  if (innerWidth < 761) scrollTo(0, 0);
});

// ---------- alerts ----------
const RING_SECONDS = 60, ALERT_POLL = 4000;
let audio = null, beeps = null, rangAt = null, seenLog = null;
const soundOn = () => memory.get("page-sound") !== "off";

function beep() {
  const now = audio.currentTime;
  for (const [at, hz] of [[0, 880], [0.18, 660], [0.36, 880]]) {
    const osc = audio.createOscillator(), vol = audio.createGain();
    osc.frequency.value = hz; osc.connect(vol).connect(audio.destination);
    vol.gain.setValueAtTime(0.0001, now + at);
    vol.gain.exponentialRampToValueAtTime(0.22, now + at + 0.015);
    vol.gain.exponentialRampToValueAtTime(0.0001, now + at + 0.17);
    osc.start(now + at); osc.stop(now + at + 0.18);
  }
}
function startSound() {
  stopSound();
  if (!soundOn()) return;
  try { audio = audio || new AudioContext(); audio.resume(); } catch { return; }       // no sound on this device: the screen still shows it
  const until = Date.now() + RING_SECONDS * 1000;
  beep();
  beeps = setInterval(() => (Date.now() < until ? beep() : stopSound()), 1400);
}
function stopSound() { clearInterval(beeps); beeps = null; }

const answer = guard(async (word, r) => {
  stopSound();
  await api("/api/alerts/answer", { answer: word });
  rangAt = null;
  $("ring").hidden = true;
  if (word === "later") return toast("It will ring again in 1 hour.");
  if (r.key !== openKey || document.body.classList.contains("listing")) { await load(); show(r.key); }
});
function showRing(r) {
  const box = $("ring");
  if (!r) { stopSound(); rangAt = null; box.hidden = true; return; }
  const open = r.key === openKey && !document.body.classList.contains("listing");
  box.replaceChildren(el("p", {}, el("b", {}, r.title), " ", el("span", {}, `${[r.amount, r.when.number != null ? `${r.when.number} ${r.when.text}` : r.when.text.toLowerCase()].filter(Boolean).join(", ")}. Ring ${r.ring} of ${r.of}.${r.team_phone ? ` The ${r.team} phone is ringing too.` : ""}`)),
    el("button", { onclick: () => answer("seen", r) }, open ? "I’ve seen it" : "Show me"), el("button", { onclick: () => answer("later", r) }, "Ring me in 1 hour"));
  box.hidden = false;
  if (r.at !== rangAt) { rangAt = r.at; startSound(); }
}
function applyAlerts(a) {
  alertView = a;
  $("arrive").hidden = !(demo && a.can_arrive);
  $("reset").classList.toggle("only", !a.can_arrive);
  $("alerts").textContent = `Alerts: ${soundOn() || a.phones.some((p) => p.on) ? "on" : "off"}`;
  showRing(a.ringing);
  const news = a.log.filter((x) => x.level !== "ring" && x.status === "told"), id = (x) => x.key + x.level;
  const fresh = seenLog && news.find((x) => !seenLog.has(id(x)));
  seenLog = new Set(news.map(id));
  if (fresh && !a.ringing) { toast(fresh.key.startsWith("nine:") ? fresh.title : `New: ${fresh.title}`); return true; }
  return false;
}
async function pollAlerts() {
  try {
    if (!film.active) {
      const a = await api("/api/alerts");
      if (!film.active && applyAlerts(a) && $("sheet").open === false) { await load(); drawList(); }      // the list learns about it, the open work stays as it is
    }
  } catch { /* the next check tries again */ }
  setTimeout(pollAlerts, ALERT_POLL);
}
const RULES = [["Rings", "A changed bank account, or the same bill twice over $1,000, on a bill due today. A payment over $1,000 the bank has not confirmed."],
  ["Notifies at once", "The same two problems when the bill is not due yet. The first bill from a new company, or a bill from a new sender address. A customer who says you made a mistake."],
  ["Waits for 9 AM", "Promised refunds, replies and small double bills, in one message."], ["Stays quiet", "Price rises go in the morning email. Other emails are not mentioned."]];
const SAID = { ringing: "Ringing", later: "Ringing again in 1 hour", seen: "You saw it", missed: "Missed", told: "Notified", closed: "Dealt with" };

function alertSheet(a) {
  applyAlerts(a);
  const set = (who, action, done) => guard(async () => { alertSheet(await api("/api/alerts/phone", { who, action })); if (done) toast(done); });
  const page = el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, "This page"), el("small", {}, "Makes a sound while it is open")),
    el("button", { class: "plain", "aria-label": soundOn() ? "Turn off the sound on this page" : "Turn on the sound on this page", onclick: () => { memory.set("page-sound", soundOn() ? "off" : null); if (!soundOn()) stopSound(); alertSheet(alertView); } }, soundOn() ? "Turn off" : "Turn on")));
  const phone = (p) => el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, p.id === "owner" ? "Your phone" : `${p.name} phone`), el("small", {}, p.about)),
    el("button", { class: "plain", "aria-label": `${p.on ? "Turn off" : "Turn on"} phone alerts for ${p.name}`, onclick: set(p.id, p.on ? "off" : "on") }, p.on ? "Turn off" : "Turn on")),
    p.on ? el("div", {}, el("small", {}, "Channel name"), el("code", {}, p.channel),
      el("div", { class: "links" }, el("button", { class: "plain", onclick: copy(() => p.channel, "Copied.") }, "Copy"), el("button", { class: "plain", onclick: set(p.id, "test", "Test sent. Check that phone.") }, "Ring this phone now"))) : null,
    p.error ? el("p", { class: "warn" }, p.error) : null);
  const how = a.phones.some((p) => p.on) && el("ol", {}, el("li", {}, "Install the free app called ntfy on the phone."), el("li", {}, "In ntfy, press + and paste the channel name. Keep that name private."),
    el("li", {}, "On Android, open ntfy’s settings and turn on “Keep alerting for highest priority”, so it keeps ringing. On iPhone it is a normal notification."));
  sheet("Alerts", el("div", { class: "alerts" }, el("h4", {}, "What rings"), page, ...a.phones.map(phone), how || null,
    el("p", { class: "legend" }, "Phones ring even when this page is closed, as long as the app is running. Messages never include names, amounts or bank details."),
    el("h4", {}, "When it rings"), el("dl", {}, ...RULES.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])),
    el("p", { class: "legend" }, "It rings from 8 AM to 9 PM, up to 3 times, 5 minutes apart. If a team does not answer, your phone rings."),
    a.log.length ? el("h4", {}, "Latest") : null, ...a.log.map((x) => el("p", { class: "logline" }, el("b", {}, SAID[x.status] || x.status), " " + x.title, el("small", {}, new Date(x.at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }))))));
}
$("alerts").addEventListener("click", guard(async () => alertSheet(await api("/api/alerts"))));

// ---------- the demo strip ----------
$("arrive").addEventListener("click", guard(async () => {
  film.stop();
  $("arrive").hidden = true;
  const before = new Set(view.items.map((i) => i.key));
  const a = await api("/api/demo/arrive", {});
  await load();
  show((view.items.find((i) => !before.has(i.key)) || view.items[0]).key, false);
  applyAlerts(a);
  film.play(openKey);
}));
$("reset").addEventListener("click", guard(async () => {
  film.stop();
  await api("/api/demo/reset", {});
  seenLog = null;
  await load();
  show((view.items[0] || {}).key, false);
  applyAlerts(await api("/api/alerts"));
  film.play(openKey);
}));
$("morning").addEventListener("click", guard(async () => {
  const m = await api("/api/report/morning");
  sheet("Morning email", el("div", { class: "letter" }, el("dl", {}, el("dt", {}, "Subject"), el("dd", {}, m.subject)), el("div", { class: "body" }, m.body)),
    typeof morningSend === "function" ? morningSend() : el("p", { class: "legend" }, `This is a preview. ${demo ? "The demo is not connected to email, so it is" : "This app cannot send email, so it is"} never sent.`), el("br"));
}));

// ---------- start ----------
async function load() {
  view = await api("/api/report");
  $("day").textContent = view.today_text;
  if (typeof liveHead === "function") liveHead();
}
async function start() {
  const slow = setTimeout(() => $("case").replaceChildren(el("div", { class: "calm" }, el("p", {}, "Opening your report…"))), 600);
  try {
    const mode = (await api("/api/mode")).mode;
    demo = mode === "demo";
    if (mode === "live") {                                         // a real inbox on the owner's own computer
      await new Promise((ok, bad) => document.head.append(el("script", { src: "static/live.js", onload: ok, onerror: () => bad(new Error("A part of the page is missing.")) })));
      clearTimeout(slow);
      return await startLive();
    }
    if (demo) headers["X-Demo-User"] = "grace";                     // the owner. With real sign-in, the server decides who you are.
    $("demo").hidden = !demo;
    await load();
    const a = await api("/api/alerts");
    clearTimeout(slow);
    show((view.items[0] || {}).key || null, false);
    applyAlerts(a);
    if (demo && !memory.get("film-seen")) film.play(openKey, () => memory.set("film-seen", "yes"));
    pollAlerts();
  } catch (e) {
    clearTimeout(slow);
    $("list").replaceChildren();
    $("case").replaceChildren(el("div", { class: "calm" }, el("h2", {}, e.status === 403 ? "This page is for the owner" : e.status === 401 ? "Please sign in first" : "The page could not load"),
      e.live ? el("p", {}, e.message) : e.status ? el("p", {}, el("a", { href: "/" }, "Go to the main page")) : el("p", {}, "Check that the app is running, then try again."), e.status ? "" : el("button", { class: "btn main", onclick: start }, "Try again")));
  }
  if (!film.active) document.documentElement.classList.remove("first");      // the film did not take over from its first picture
}
start();
