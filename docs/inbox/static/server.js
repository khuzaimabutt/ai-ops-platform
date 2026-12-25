"use strict";
// Stands in for the server in the free online copy. The findings, emails, bills and results were recorded from the real app (data.js).
// This file only remembers what was decided and adds up what is left. Nothing leaves the browser.
const offlineApi = (() => {      // closed off, so its names never clash with the page's own
const RING_GAP = 5 * 60e3, RING_LATER = 60 * 60e3, RINGS = 3, SAVED = "inbox-demo";
const MONEY = { bank: "could go to the wrong account", duplicate: "could be paid twice", sender: "to check before you pay", new: "to check before you pay", price: "more than usual", refund: "to give back", check: "to check" };
const usd = (cents) => "$" + (cents / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const copyOf = (x) => JSON.parse(JSON.stringify(x)), fresh = () => ({ arrived: false, decided: {}, ring: null });
const fail = (status, detail) => { throw Object.assign(new Error(detail), { status }); };
let state = fresh();
try { state = JSON.parse(sessionStorage.getItem(SAVED)) || state; } catch { /* storage is blocked: start fresh */ }
const save = () => { try { sessionStorage.setItem(SAVED, JSON.stringify(state)); } catch { /* it still works until the page is closed */ } };

function reportView() {
  const v = copyOf(RECORDED.views[state.arrived ? 1 : 0]), done = Object.entries(state.decided).sort((a, b) => b[1].n - a[1].n);
  v.items = v.items.filter((i) => !state.decided[i.key]);
  v.done = done.filter(([, d]) => d.action !== "snooze").map(([key, d]) => ({ ...copyOf(RECORDED.decisions[key][d.action].done), note: d.note, at: d.at }));
  v.tomorrow = done.filter(([, d]) => d.action === "snooze").map(([key, d]) => ({ key, who: RECORDED.views[1].items.find((i) => i.key === key).who, note: d.note }));
  v.snoozed = v.tomorrow.length;
  const add = (kinds) => v.items.filter((i) => kinds.includes(i.kind)).reduce((n, i) => n + i.amount_c, 0), give = add(["refund"]), risk = add(["bank", "duplicate", "price"]), sums = new Map();
  v.totals = { give_back: give ? usd(give) : null, at_risk: risk ? usd(risk) : null, late: v.items.filter((i) => (i.late || 0) > 0).length };
  for (const b of ["now", "soon", "wait"]) v.totals[b] = v.items.filter((i) => i.bucket === b).length;
  for (const i of v.items) if (i.bucket === "now" && i.amount_c) sums.set(MONEY[i.kind], (sums.get(MONEY[i.kind]) || 0) + i.amount_c);
  v.money = [...sums].map(([text, c]) => ({ amount: usd(c), text, own_line: text.includes("could") }));
  return v;
}
function morning() {
  const v = reportView(), now = v.totals.now, out = [`Good morning ${v.owner},`, ""], day = new Date(v.today + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" });
  for (const [b, name] of [["now", "NEEDS YOU NOW"], ["soon", "DUE SOON"], ["wait", "CAN WAIT"]]) {
    const rows = v.items.filter((i) => i.bucket === b);
    if (rows.length) out.push(name, ...rows.map((i) => `- ${i.title} (${i.when.number ? `${i.when.number} ${i.when.text}` : i.when.text.toLowerCase()}${i.amount ? ", " + i.amount : ""})`), "");
  }
  out.push("Open the report to see the proof and decide. Nothing has been changed or sent.");
  return { subject: `${now ? `${now} ${now === 1 ? "thing needs" : "things need"} you now` : "Nothing needs you today"}, ${day}`, body: out.join("\n") };
}
function act({ key, action, note = "" }) {
  const recorded = RECORDED.decisions[key], old = state.decided[key];
  if (action === "undo") {
    if (!old) fail(400, "There is nothing to undo.");
    delete state.decided[key];
    return copyOf(recorded[old.action].undo);
  }
  if (old && old.action !== "snooze") fail(400, "This has already been decided.");
  if (!recorded || !RECORDED.views[state.arrived ? 1 : 0].items.some((i) => i.key === key)) fail(400, "This is no longer a problem in the books. Refresh the page.");
  if (action === "dismiss" && note.trim().length < 3) fail(400, "Please say why it's not a problem.");
  const r = recorded[action] || fail(400, "Unknown action.");
  if (r.code !== 200) fail(r.code, r.answer.detail);
  const now = new Date(), two = (n) => String(n).padStart(2, "0");
  state.decided[key] = { action, note: action === "approve" ? "" : note.trim(), n: Math.max(0, ...Object.values(state.decided).map((d) => d.n)) + 1, at: `${RECORDED.views[0].today}T${two(now.getHours())}:${two(now.getMinutes())}:${two(now.getSeconds())}` };
  return copyOf(r.answer);
}
function alertsView() {
  const r = state.ring, open = r && !state.decided[r.key], now = Date.now();
  let ringing = null, status = r && r.answer;
  if (r && !open) status = status === "seen" ? "seen" : "closed";
  else if (r && r.answer !== "seen") {
    const turn = Math.floor((now - r.from) / RING_GAP);      // below zero: "ring me in 1 hour" is still waiting
    status = turn < 0 ? "later" : turn < RINGS ? "ringing" : "missed";
    if (status === "ringing") ringing = { ...copyOf(RECORDED.ringing), ring: turn + 1, at: new Date(r.from + turn * RING_GAP).toISOString() };
  }
  return { ringing, log: r ? [{ key: r.key, level: "ring", status, rings: 1, at: new Date(r.from).toISOString(), title: RECORDED.ringing.title }] : [], can_arrive: !state.arrived, phones: copyOf(RECORDED.phones) };
}
const ANSWERS = {
  "/api/mode": () => ({ mode: "demo" }), "/api/report": reportView, "/api/report/morning": morning, "/api/report/act": act, "/api/alerts": alertsView,
  "/api/alerts/answer": ({ answer }) => { if (state.ring) state.ring = answer === "seen" ? { ...state.ring, answer } : { ...state.ring, from: Date.now() + RING_LATER }; return { ok: true }; },
  "/api/alerts/phone": () => fail(400, "This online copy cannot ring a phone. That needs the app running on a computer or a server."),
  "/api/demo/arrive": () => { if (state.arrived) fail(400, "Every demo email has already arrived. Reset the demo to see them again."); state.arrived = true; state.ring = { key: RECORDED.ringing.key, from: Date.now() }; return alertsView(); },
  "/api/demo/reset": () => { state = fresh(); return { ok: true }; },
};
function bill(id) {
  const [key, d] = Object.entries(state.decided).find(([k, x]) => RECORDED.decisions[k][x.action].bills[id]) || [];
  return copyOf(key ? RECORDED.decisions[key][d.action].bills[id] : RECORDED.bills[id] || fail(404, "Not found."));
}
return async (path, body) => {
  const [, kind, id] = path.match(/^\/api\/report\/(email|bill)\/(.+)$/) || [];
  if (kind) return kind === "bill" ? bill(decodeURIComponent(id)) : copyOf(RECORDED.emails[decodeURIComponent(id)] || fail(404, "Not found."));
  const out = (ANSWERS[path] || (() => fail(404, "Not found.")))(body || {});
  if (body) save();
  return out;
};
})();
