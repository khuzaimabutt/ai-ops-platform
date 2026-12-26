"use strict";
// The page on a real inbox: connecting it, the first reading, and whether it is still connected. Loaded only by `python -m aiops live`.
let inbox = null, begun = false;
const clockText = (iso) => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
const plural = (n, one, many) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

function liveHead() {
  const firm = inbox.firm || "Your inbox", letters = firm.split(/[^\p{L}\p{N}]+/u).filter(Boolean).map((w) => w[0].toUpperCase()).slice(0, 2).join("");
  document.title = `${firm} · What needs you`;
  document.querySelector(".top .mark").textContent = letters || "?";
  document.querySelector(".top b.firm").textContent = firm;
  const day = new Date().toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  $("day").textContent = !inbox.ready ? day : `${day} · ${inbox.error ? "Cannot read new email" : inbox.checked_at ? `Checked ${clockText(inbox.checked_at)}` : "Checking"}`;
  $("day").classList.toggle("bad", Boolean(inbox.error && inbox.ready));
  for (const id of ["alerts", "morning", "inbox"]) if ($(id)) $(id).hidden = !inbox.ready;
}

// ---------- connecting ----------
function side(title, ...lines) { $("list").replaceChildren(el("h1", { tabindex: "-1" }, title), ...lines.map((x) => el("p", { class: "sum" }, x))); }

function connectScreen(folder = false) {
  document.body.classList.remove("listing");
  $("back").hidden = true; $("notice").hidden = true; $("ring").hidden = true;
  side("Not connected yet", "It reads your email, finds the bills in it, and puts the few that need you on top.", "It learns what is normal from the last 13 months of bills.");
  const input = (name, label, hint, more = {}) => {
    const box = el("input", { id: `in-${name}`, name, type: "text", autocomplete: "off", spellcheck: "false", ...more, ...(hint ? { "aria-describedby": `hint-${name}` } : {}) });
    return [el("div", { class: "field" }, el("label", { for: `in-${name}` }, label), box, hint ? el("small", { id: `hint-${name}` }, hint) : null), box];
  };
  const [ownerRow, owner] = input("owner", "Your first name", "", { required: true, maxlength: 60 }), [firmRow, firm] = input("firm", "Company", "You can leave this empty.", { maxlength: 80 });
  const [addressRow, address] = input("address", folder ? "Your own email address" : "Email address", folder ? "So it knows which emails are yours." : "", { required: !folder, type: "email" });
  const [passwordRow, password] = input("password", "App password", "Not your normal password. It is locked with your Windows account and never leaves this computer, except to your mail server.", { required: true, type: "password" });
  const [hostRow, host] = input("host", "Mail server", "Only for company addresses, like imap.yourcompany.com. Gmail, Yahoo and iCloud are filled in for you.");
  const [pathRow, path] = input("folder", "Folder with emails", "It reads .eml and .mbox files, and the mail of Thunderbird.", { required: true });
  const problem = el("p", { class: "problem", role: "alert", hidden: true }), go = el("button", { class: "btn main", type: "submit" }, folder ? "Read this folder" : "Connect and read");
  const outlook = el("details", { open: folder }, el("summary", {}, "Outlook.com or Hotmail?"), el("ol", {},
    el("li", {}, "Microsoft does not let small apps like this one sign in with a password."), el("li", {}, "Install the free mail program Thunderbird and sign in to Outlook there. It keeps a copy of your mail on this computer."),
    el("li", {}, inbox.thunderbird ? "Thunderbird was found here. " : "Then come back to this screen.", inbox.thunderbird ? el("button", { class: "link", type: "button", onclick: () => { path.value = inbox.thunderbird; address.focus(); } }, "Read its mail") : null)));
  const known = /@(gmail|googlemail|yahoo|ymail|icloud|me|aol|zoho|fastmail|gmx)\.com$/i, needHost = () => { hostRow.hidden = !address.value.includes("@") || !address.value.split("@")[1].includes(".") || known.test(address.value.trim()); };
  if (!folder) { address.addEventListener("input", needHost); needHost(); }
  const send = async (path_, data) => {
    go.disabled = true; problem.hidden = true; const was = go.textContent; go.textContent = "Connecting…";
    try { inbox = await api(path_, data); password.value = ""; await reading(); } catch (e) { problem.textContent = e instanceof TypeError ? "No connection to the app. Check that its window is still open." : e.message; problem.hidden = false; go.disabled = false; go.textContent = was; }
  };
  const form = el("form", { class: "connect", onsubmit: (e) => { e.preventDefault(); send(folder ? "/api/inbox/folder" : "/api/inbox/connect", Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, v.trim()]))); } },
    el("div", { class: "two" }, ownerRow, firmRow), ...(folder ? [pathRow, addressRow] : [addressRow, passwordRow, hostRow]),
    folder ? null : el("details", {}, el("summary", {}, "How do I get an app password?"), el("ol", {},
      el("li", {}, "Gmail: turn on 2-Step Verification in your Google account."), el("li", {}, "Open ", el("a", { href: "https://myaccount.google.com/apppasswords", target: "_blank", rel: "noopener noreferrer" }, "myaccount.google.com/apppasswords"), "."),
      el("li", {}, "Type any name, press Create, and paste the 16 letters here."), el("li", {}, "You can delete that app password there at any time, and this app is locked out."))),
    folder ? outlook : null, problem, el("div", { class: "go" }, go, el("button", { class: "link", type: "button", onclick: () => connectScreen(!folder) }, folder ? "Connect a mail account instead" : "Outlook, or a folder of emails"), el("button", { class: "link", type: "button", onclick: () => send("/api/inbox/sample", {}) }, "Try it with made-up emails")));
  $("case").replaceChildren(el("div", { class: "calm" }, el("h2", { tabindex: "-1" }, folder ? "Read emails from a folder" : "Connect your inbox"),
    el("p", {}, "It only reads. It cannot delete or pay anything, or write to anyone but you, and your emails stay on this computer."), form));
  owner.focus({ preventScroll: true });
}

async function reading() {
  liveHead();
  const bar = el("progress", { max: "1", "aria-label": "Emails read" }), text = el("p", { role: "status" }, "Opening your inbox…"), stop = el("button", { class: "btn", onclick: guard(disconnect) }, "Stop and disconnect");
  side("Reading your emails", "The last 30 days, and bills from the last 13 months.");
  $("case").replaceChildren(el("div", { class: "calm" }, el("h2", { tabindex: "-1" }, "Reading your emails"), text, bar, el("p", {}, "The first time can take some minutes. You can leave this page open and do something else."), stop));
  while (!inbox.ready) {
    await wait(700);
    inbox = await api("/api/inbox").catch(() => inbox);
    if (!inbox.connected) return connectScreen();
    const [done, total] = inbox.progress;
    if (total) { bar.max = total; bar.value = done; } else bar.removeAttribute("value");
    text.textContent = inbox.error || (total ? `${done.toLocaleString("en-US")} of ${plural(total, "email", "emails")}` : "Looking for bills…");
  }
  await opened();
  $("notice").replaceChildren(el("p", {}, el("b", {}, `Read ${plural(inbox.emails, "email", "emails")}.`), ` Found ${plural(inbox.bills, "bill", "bills")} from ${plural(inbox.companies, "company", "companies")}.`), inbox.bank ? "" : el("button", { onclick: () => bankSheet() }, "Add your bank file"));
  $("notice").hidden = false;
}

// ---------- the bank's file ----------
const fileText = async (f) => {
  const bytes = await f.arrayBuffer();
  try { return new TextDecoder("utf-8", { fatal: true }).decode(bytes); } catch { return new TextDecoder("windows-1252").decode(bytes); }
};
const shortDate = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
async function refresh() { liveHead(); await load(); show((view.items.find((i) => i.key === openKey) || view.items[0] || {}).key || null, false); }
function bankSheet() {
  const pick = el("input", { type: "file", id: "bank-file", accept: ".csv,.ofx,.qfx,.txt", hidden: true }), problem = el("p", { class: "problem", role: "alert", hidden: true });
  const choose = el("button", { class: "btn main", onclick: () => pick.click() }, inbox.bank ? "Add a newer file" : "Choose the file");
  pick.addEventListener("change", async () => {
    if (!pick.files.length) return;
    problem.hidden = true; choose.disabled = true;
    try {
      const before = new Set(view.items.map((i) => i.key));
      inbox = await api("/api/bank", { text: await fileText(pick.files[0]) });
      await refresh();
      const found = view.items.filter((i) => !before.has(i.key));
      if (found.length) show(found[0].key, false);
      $("sheet").close();
      toast(`${plural(inbox.new, "new bank line", "new bank lines")}. ${found.length ? plural(found.length, "new thing needs", "new things need") + " a look." : "Nothing new to look at."}`);
    } catch (e) { problem.textContent = e.message; problem.hidden = false; choose.disabled = false; pick.value = ""; }
  });
  const remove = inbox.bank && el("button", { class: "btn", onclick: guard(async () => { inbox = await api("/api/bank/remove", {}); await refresh(); $("sheet").close(); toast("The bank lines were erased."); }) }, "Erase the bank lines");
  sheet("Your bank file", el("div", { class: "letter" }, inbox.bank ? el("dl", {}, el("dt", {}, "Lines"), el("dd", {}, inbox.bank.lines.toLocaleString("en-US")), el("dt", {}, "From"), el("dd", {}, shortDate(inbox.bank.from)), el("dt", {}, "To"), el("dd", {}, shortDate(inbox.bank.to))) : null,
    el("p", {}, "With the list of payments from your bank it can also find:"), el("ul", { class: "plain-list" }, el("li", {}, "a client who paid you twice"), el("li", {}, "a bill you paid twice, or never paid"), el("li", {}, "money that left for a bill you put on hold")),
    el("p", {}, "In your online bank, open the account, choose Export or Download, and pick CSV or OFX. The file stays on this computer. It never signs in to your bank."), problem, pick, el("div", { class: "go" }, choose, remove || null)));
}

// ---------- the status ----------
async function disconnect() {
  inbox = await api("/api/inbox/disconnect", {});
  if ($("sheet").open) $("sheet").close();
  view = null; openKey = null; seenLog = null;
  liveHead(); connectScreen();
  toast("Disconnected. The emails and the password were erased from this computer.");
}

// ---------- the morning email ----------
function morningSend() {
  const m = inbox.morning, problem = el("p", { class: "problem", role: "alert", hidden: !m.error }, m.error || "");
  if (!m.can || inbox.on_phone) return el("p", { class: "legend" }, m.on ? `It is sent to ${m.to} every morning after 8.` : m.can ? "It is only shown here. You can have it sent to you from the computer." : "This is a preview. With a connected mail account, it can be sent to you every morning.");
  const host = el("input", { id: "in-smtp", type: "text", value: m.host, autocomplete: "off", spellcheck: "false" });
  const button = el("button", { class: "plain", "aria-label": m.on ? "Stop sending the morning email" : "Send me the morning email every day", onclick: async () => {
    button.disabled = true; problem.hidden = true; const was = button.textContent; if (!m.on) button.textContent = "Sending…";
    try {
      inbox = await api("/api/inbox/morning", { on: !m.on, host: m.known || m.on ? "" : host.value.trim() });
      box.replaceWith(morningSend());
      toast(m.on ? "It is no longer sent." : `Sent. Look in ${m.to}. The next one comes tomorrow morning.`);
    } catch (e) { problem.textContent = e instanceof TypeError ? "No connection to the app." : e.message; problem.hidden = false; button.disabled = false; button.textContent = was; }
  } }, m.on ? "Turn off" : "Turn on");
  const box = el("div", { class: "alerts" }, el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, "Send it to me every morning"), el("small", {}, m.on ? `After 8 AM, to ${m.to}` : `Only to ${m.to}. The first one is sent as soon as you turn it on.`)), button),
    m.known || m.on ? null : el("div", { class: "field" }, el("label", { for: "in-smtp" }, "Mail server for sending"), host), problem),
    el("p", { class: "legend" }, "The computer has to be on. This is the only email the app can send."));
  return box;
}

// ---------- the page on a phone ----------
function drawCode(rows) {
  const edge = 4, n = rows.length + edge * 2, c = el("canvas", { width: n * 8, height: n * 8, role: "img", "aria-label": "Code to scan with your phone" }), g = c.getContext("2d");
  g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height); g.fillStyle = "#000";
  rows.forEach((row, y) => [...row].forEach((v, x) => { if (v === "1") g.fillRect((x + edge) * 8, (y + edge) * 8, 8, 8); }));
  return c;
}
const phoneSheet = guard(async () => phoneShow(await api("/api/phone")));
function phoneShow(p) {
  const problem = el("p", { class: "problem", role: "alert", hidden: true });
  const act = (action, more = {}, done) => async () => { try { phoneShow(await api("/api/phone", { action, ...more })); if (done) toast(done); } catch (e) { problem.textContent = e instanceof TypeError ? "No connection to the app." : e.message; problem.hidden = false; } };
  const code = p.code && el("div", { class: "scan" }, drawCode(p.code.rows), el("ol", {}, el("li", {}, "Put your phone on the same Wi-Fi as this computer."), el("li", {}, "Point its camera at this code and open the link."), el("li", {}, "If Windows asks about Python and networks, choose Private networks only."),
    el("li", {}, `The code works once, for ${p.code.minutes} minutes.`)));
  sheet("Open on your phone", el("div", { class: "letter" }, code || null,
    p.on ? null : el("p", {}, "See the same page on your phone and decide from there, while this computer is on and both use the same Wi-Fi."),
    p.on ? null : el("p", {}, "Only turn this on for a Wi-Fi you trust, like at home. The page is not encrypted on its way to the phone, so someone else on that Wi-Fi who knows how could read along."),
    p.moved ? el("p", { class: "problem" }, "This computer has another address on the network now, so phones cannot open the page. Turn it on again and scan the new code.") : null, problem,
    ...p.phones.map((x) => el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, x.name), el("small", {}, `Can open the page since ${shortDate(x.since)}`)), el("button", { class: "plain", "aria-label": `Remove ${x.name}`, onclick: act("remove", { id: x.id }, "Removed. It cannot open the page any more.") }, "Remove")))),
    el("div", { class: "go" }, p.on ? el("button", { class: p.code ? "btn" : "btn main", onclick: act("code") }, p.phones.length || !p.code ? "Add a phone" : "New code") : el("button", { class: "btn main", onclick: act("on") }, "Turn on and show the code"),
      p.on ? el("button", { class: "btn", onclick: act("off", {}, "Turned off. Phones cannot open the page now.") }, "Turn off") : null)));
  if (p.code) waitForPhone(p.phones.map((x) => x.id), document.querySelector(".scan"));
}
async function waitForPhone(had, shown) {
  while (shown.isConnected && $("sheet").open) {
    await wait(2000);
    const now = await api("/api/phone").catch(() => null), fresh = now && now.phones.find((x) => !had.includes(x.id));
    if (fresh && shown.isConnected && $("sheet").open) { phoneShow(now); return toast(`${fresh.name} can open the page now.`); }
  }
}

const inboxSheet = guard(async () => {
  inbox = await api("/api/inbox"); liveHead();
  const erase = el("button", { class: "btn", onclick: () => { erase.replaceWith(el("button", { class: "btn main", onclick: guard(disconnect) }, "Yes, disconnect and erase everything")); } }, "Disconnect and erase");
  sheet("Your inbox", el("div", { class: "letter" }, el("dl", {}, el("dt", {}, "Reading"), el("dd", {}, inbox.sample ? "Made-up emails" : inbox.name), el("dt", {}, "Last checked"), el("dd", {}, inbox.checked_at ? clockText(inbox.checked_at) : "Not yet"),
    el("dt", {}, "Found"), el("dd", {}, `${plural(inbox.emails, "email", "emails")}, ${plural(inbox.bills, "bill", "bills")} from ${plural(inbox.companies, "company", "companies")}`), ...(inbox.on_phone ? [] : [el("dt", {}, "Kept in"), el("dd", {}, inbox.folder)])),
  inbox.error ? el("p", { class: "problem" }, inbox.error) : null, el("p", {}, inbox.on_phone ? "It checks for new email every minute while the computer is on. To change how it is connected, use the computer." : "It checks for new email every minute while the app is running, and it only reads."),
    inbox.on_phone ? null : el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, "Open on your phone"), el("small", {}, inbox.door ? (inbox.phones.length ? `${plural(inbox.phones.length, "phone", "phones")} can open this page on your Wi-Fi` : "On, but no phone was added yet") : "Look and decide from your phone, on the same Wi-Fi")), el("button", { class: "plain", onclick: phoneSheet }, inbox.door ? "Open" : "Set up"))),
    inbox.on_phone ? null : el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, "Your bank file"), el("small", {}, inbox.bank ? `${plural(inbox.bank.lines, "line", "lines")}, up to ${shortDate(inbox.bank.to)}` : "Finds double and missing payments")), el("button", { class: "plain", onclick: bankSheet }, inbox.bank ? "Open" : "Add"))),
    inbox.autostart == null || inbox.on_phone ? null : el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, "Start with Windows"), el("small", {}, inbox.autostart ? "It checks your mail as soon as the computer is on" : "Now it only runs after you open it")), el("button", { class: "plain", "aria-label": inbox.autostart ? "Do not start with Windows" : "Start with Windows", onclick: guard(async () => { inbox = await api("/api/inbox/autostart", { on: !inbox.autostart }); inboxSheet(); }) }, inbox.autostart ? "Turn off" : "Turn on"))),
  el("div", { class: "go" }, el("button", { class: "btn main", onclick: guard(async () => { await api("/api/inbox/check", {}); toast("Checking now."); $("sheet").close(); }) }, "Check now"), ...(inbox.on_phone ? [] : [erase, el("button", { class: "link", onclick: guard(async () => { await api("/api/inbox/quit", {}); $("sheet").close(); toast("The app is closing. Open it again with the start file."); }) }, "Close the app")]))));
});

async function opened() {
  await load();
  liveHead();
  show((view.items[0] || {}).key || null, false);
  applyAlerts(await api("/api/alerts"));
  if (!begun) { begun = true; pollAlerts(); follow(); }
}
async function follow() {
  for (;;) {
    await wait(5000);
    const before = inbox;
    inbox = await api("/api/inbox").catch(() => ({ ...inbox, error: inbox.on_phone ? "No connection to the computer. Check that it is on, and that this phone uses the same Wi-Fi." : "The app is not running. Open it again with the start file." }));
    liveHead();
    if (inbox.ready && before.ready && inbox.emails !== before.emails) {
      const known = new Set(view.items.map((i) => i.key));
      await guard(load)();
      liveHead(); drawList();
      if (!openKey && view.items.length) show(view.items[0].key, false);
      const n = view.items.filter((i) => !known.has(i.key)).length;
      if (n) toast(n === 1 ? `New: ${view.items.find((i) => !known.has(i.key)).title}` : `${n} new things need a look.`);
    }
  }
}
async function startLive() {
  document.body.classList.add("live");
  document.querySelector(".top nav").prepend(el("button", { id: "inbox", onclick: inboxSheet }, "Inbox"));
  inbox = await api("/api/inbox");
  liveHead();
  if (!inbox.ready && inbox.on_phone) { side("Not connected yet"); return void $("case").replaceChildren(el("div", { class: "calm" }, el("h2", {}, "Connect your inbox on the computer first"), el("p", {}, "Then open this page again."))); }
  if (!inbox.connected) return connectScreen();
  if (!inbox.ready) return reading();
  return opened();
}
