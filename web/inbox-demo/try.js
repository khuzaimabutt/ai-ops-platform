"use strict";
// Checks a pasted bill, alone or next to an older one from the same company. Everything stays in this page: it has no way to send anything (see the policy in the page's head).
const $ = (id) => document.getElementById(id), PRICE_JUMP = PATTERNS.price_jump;
const el = (tag, attrs = {}, ...kids) => { const x = document.createElement(tag); for (const [k, v] of Object.entries(attrs)) x.setAttribute(k, v); x.append(...kids.flat().filter((k) => k != null)); return x; };
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const money = (cents, cur) => cur + (cents / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nice = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });

function letter(text) {
  const lines = billReader.tidy(text).split("\n"), head = {};
  let n = 0;
  for (; n < lines.length; n++) {                      // "From: ...", "Subject: ..." as mail programs copy them
    const m = lines[n].match(/^(from|to|cc|subject|date|sent|reply-to)\s*:\s*(.*)$/i);
    if (m) head[m[1].toLowerCase()] = m[2]; else if (lines[n] || n > 12 || !Object.keys(head).length) break;
  }
  const body = lines.slice(n).join("\n").trim(), first = body.split("\n")[0] || "", at = new Date((head.date || head.sent || "").replace(/ at /, " "));
  const sent = Number.isNaN(at.getTime()) ? today() : `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, "0")}-${String(at.getDate()).padStart(2, "0")}`;
  const address = ((head.from || "").match(/[^\s<>"',;:()]+@[^\s<>"',;:()]+\.[^\s<>"',;:()]+/) || [""])[0].toLowerCase(), subject = head.subject || (first.length <= 90 ? first : "");
  return { body, subject, sent, dated: !Number.isNaN(at.getTime()), address, bill: billReader.read(subject, body, sent), changed: billReader.changed(body) };
}

function check(now, old) {
  const out = [], b = now.bill, was = old && old.bill, add = (headline, facts, sign, advice, marks) => out.push({ headline, facts, sign, advice, marks });
  const known = was ? was.banks.map((x) => x[0]) : old ? billReader.accounts(old.body).map((x) => x[0]) : [], asked = b ? b.banks : billReader.accounts(now.body), strange = asked.find((x) => !known.includes(x[0]));
  const call = ["Call them on a number from an older bill.", "Don’t use a number from this email, and don’t reply to it."];
  if (known.length && strange) add("This bill has a new bank account", [["The older bill asked for", known[0]], ["This one asks for", strange[0]]], "→", call, [strange[1]]);
  else if (old && old.body && strange && !known.length) add("They gave no bank account before", [["The older bill had", "No account"], ["This one asks for", strange[0]]], "→", call, [strange[1]]);
  else if (now.changed && !(known.length && asked.length)) add("It says the bank account changed", [["You know them by", "Unknown"], ["This email asks for", asked.length ? asked[0][0] : "Another account"]], "→", call, [now.changed, ...(asked.length ? [asked[0][1]] : [])]);
  const site = (a) => a.split("@")[1];
  if (old && now.address && old.address && site(now.address) !== site(old.address)) add("It came from a new address", [["The older bill came from", site(old.address)], ["This one came from", site(now.address)]], "→", ["Call them on a number from an older bill.", "Don’t reply to this email."], []);
  if (b && was && b.cur === was.cur && b.amount_c && was.amount_c) {
    const gap = now.dated && old.dated ? Math.abs(Date.parse(now.sent) - Date.parse(old.sent)) / 864e5 : null, rise = b.amount_c / was.amount_c - 1;
    if (b.amount_c === was.amount_c && b.number && was.number && b.number !== was.number && gap != null && gap <= 20) add("They may have sent it twice", [["You already have", was.number], ["This one asks again", b.number]], "=", ["Pay only one.", "Same company, same amount, only days apart."], [b.said.id]);
    if (rise >= PRICE_JUMP && billReader.kindOf(b.topic) === billReader.kindOf(was.topic)) add(`This bill costs ${Math.round(rise * 100)}% more`, [["The older bill was", money(was.amount_c, was.cur)], ["This one asks for", money(b.amount_c, b.cur)]], "→", ["Were you told about this?", "If not, ask them before you pay."], [b.said.amount]);
  }
  return out;
}

function marked(text, marks) {
  const spots = marks.filter(Boolean).map((m) => [text.indexOf(m), m.length]).filter(([at]) => at >= 0).sort((a, b) => a[0] - b[0]), out = [];
  let at = 0;
  for (const [from, len] of spots) if (from >= at) { out.push(text.slice(at, from), el("mark", {}, text.slice(from, from + len))); at = from + len; }
  return [...out, text.slice(at)];
}
function show(now, old) {
  const found = check(now, old), b = now.bill, [top, ...more] = found, box = $("result");
  const read = b && b.kind !== "unread" ? [["Number", b.number || "Not found"], ["Amount", b.amount_c ? money(b.amount_c, b.cur) : "Not found"], ["Due", b.due ? nice(b.due) : "Not found"], ["Bank account", b.banks.length ? b.banks.map((x) => `ending ${x[0]}`).join(", ") : "None in it"]] : null;
  const words = [el("h3", {}, "The new bill"), el("p", { class: "words" }, ...marked(now.body, top ? top.marks : b ? [b.said.id, b.said.amount, b.said.due, ...b.banks.map((x) => x[1])] : []))];
  const values = read ? [el("h3", {}, "What it read"), el("dl", { class: "num" }, ...read.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]))] : [];
  const foot = el("p", { class: "foot" }, "These are simple rules. They can miss a trick or misread a bill, so look at it yourself before you pay.");
  if (top) {
    const long = Math.max(...top.facts.map((f) => f[1].length)) > 5;
    box.replaceChildren(el("div", { class: "alarm" }, el("h2", { tabindex: "-1" }, top.headline), el("div", { class: "swap num" + (long ? " long" : "") }, el("p", { class: "old" }, top.facts[0][0], el("b", {}, top.facts[0][1])), el("span", { class: "to", role: "img", "aria-label": top.sign === "=" ? "is the same as" : "changed to" }, top.sign), el("p", {}, top.facts[1][0], el("b", {}, top.facts[1][1])),
      el("p", { class: "call" }, el("strong", {}, top.advice[0]), " " + top.advice[1]))),
    el("div", { class: "card" }, ...(more.length ? [el("h3", {}, "It also noticed"), el("ul", {}, ...more.map((f) => el("li", {}, `${f.headline}: ${f.facts[0][1]} ${f.sign} ${f.facts[1][1]}`)))] : []), ...words, ...values, foot));
  } else {
    const [title, text] = !b ? ["No bill was found in this text", "It looks for an amount next to words like “invoice”, “amount due” or “total”. Paste the whole email, or the text of the PDF."] : b.kind === "paid" ? ["This looks like a receipt", "It says that something was paid, so there is nothing to check before paying."] : b.kind === "unread" ? ["It could not read this bill", `${b.amount_c ? `It found ${money(b.amount_c, b.cur)}, but no number, date or bank account.` : "It looks like a bill, but no amount was found. It may be in an attached file or behind a link."} In the app such a bill is shown to you, not skipped.`]
      : ["Nothing matched the checks", old && old.body ? "Same account, no big price change. That does not prove it is safe." : "Add an older bill from the same company to see if the account, the sender or the price changed."];
    box.replaceChildren(el("div", { class: "card" }, el("h2", { tabindex: "-1" }, title), el("p", {}, text), ...values, ...(now.body ? words : []), foot));
  }
}
function start() {
  $("result").replaceChildren(el("div", { class: "card" }, el("h2", {}, "The answer shows up here"), el("p", {}, "It looks for a new bank account, a new sender, a higher price and a bill that was sent twice, and marks the words it found them in.")));
}
$("form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!$("now").value.trim()) { $("now").focus(); return; }
  const old = letter($("old").value);
  show(letter($("now").value), old.body ? old : null);
  if (innerWidth < 901) $("result").scrollIntoView({ block: "start" });
  $("result").querySelector("h2").focus({ preventScroll: true });
});
$("example").addEventListener("click", () => {
  $("now").value = "From: Marsh Cleaning <accounts@marsh-cleaning-pay.example>\nDate: December 18, 2026\nSubject: Invoice MC-541 and new bank details\n\nHello,\n\nInvoice MC-541 for this month is $390.00, due December 26, 2026.\n\nPlease note that our bank details have changed. Kindly pay to the new bank account ending 7740 from now on.\n\nMarsh Cleaning Accounts";
  $("old").value = "From: Marsh Cleaning <billing@marshcleaning.example>\nDate: November 26, 2026\nSubject: Invoice MC-539 for November cleaning\n\nInvoice MC-539 for November cleaning is $390.00, due December 3, 2026.\n\nSame bank account as always, ending 2281. Questions? Call 555-0177.";
  $("form").requestSubmit();
});
$("clear").addEventListener("click", () => { $("now").value = $("old").value = ""; start(); $("now").focus(); });
start();
