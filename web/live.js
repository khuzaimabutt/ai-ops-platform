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
    el("p", {}, "It only reads. It cannot send, delete or pay anything, and your emails stay on this computer."), form));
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
const inboxSheet = guard(async () => {
  inbox = await api("/api/inbox"); liveHead();
  const erase = el("button", { class: "btn", onclick: () => { erase.replaceWith(el("button", { class: "btn main", onclick: guard(disconnect) }, "Yes, disconnect and erase everything")); } }, "Disconnect and erase");
  sheet("Your inbox", el("div", { class: "letter" }, el("dl", {}, el("dt", {}, "Reading"), el("dd", {}, inbox.sample ? "Made-up emails" : inbox.name), el("dt", {}, "Last checked"), el("dd", {}, inbox.checked_at ? clockText(inbox.checked_at) : "Not yet"),
    el("dt", {}, "Found"), el("dd", {}, `${plural(inbox.emails, "email", "emails")}, ${plural(inbox.bills, "bill", "bills")} from ${plural(inbox.companies, "company", "companies")}`), el("dt", {}, "Kept in"), el("dd", {}, inbox.folder)),
  inbox.error ? el("p", { class: "problem" }, inbox.error) : null, el("p", {}, "It checks for new email every minute while the app is running, and it only reads."),
    el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, "Your bank file"), el("small", {}, inbox.bank ? `${plural(inbox.bank.lines, "line", "lines")}, up to ${shortDate(inbox.bank.to)}` : "Finds double and missing payments")), el("button", { class: "plain", onclick: bankSheet }, inbox.bank ? "Open" : "Add"))),
    inbox.autostart == null ? null : el("section", { class: "phone" }, el("header", {}, el("div", {}, el("b", {}, "Start with Windows"), el("small", {}, inbox.autostart ? "It checks your mail as soon as the computer is on" : "Now it only runs after you open it")), el("button", { class: "plain", "aria-label": inbox.autostart ? "Do not start with Windows" : "Start with Windows", onclick: guard(async () => { inbox = await api("/api/inbox/autostart", { on: !inbox.autostart }); inboxSheet(); }) }, inbox.autostart ? "Turn off" : "Turn on"))),
  el("div", { class: "go" }, el("button", { class: "btn main", onclick: guard(async () => { await api("/api/inbox/check", {}); toast("Checking now."); $("sheet").close(); }) }, "Check now"), erase, el("button", { class: "link", onclick: guard(async () => { await api("/api/inbox/quit", {}); $("sheet").close(); toast("The app is closing. Open it again with the start file."); }) }, "Close the app"))));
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
    inbox = await api("/api/inbox").catch(() => ({ ...inbox, error: "The app is not running. Open it again with the start file." }));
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
  if (!inbox.connected) return connectScreen();
  if (!inbox.ready) return reading();
  return opened();
}
