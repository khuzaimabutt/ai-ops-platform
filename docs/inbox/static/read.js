"use strict";
// The bill reader of the app (aiops/billread.py) for the browser. The patterns in patterns.js are written by the app itself, so both use the same rules,
// and tests/test_inbox_demo.py gives both the same emails and fails when they read them differently.
const billReader = (() => {
const MONTHS = {}, SIGNS = PATTERNS.signs, DAY = 86400000;
PATTERNS.months.forEach(([name, n]) => { MONTHS[name] = n; });
const rx = ([source, flags], more = "") => new RegExp(source, flags + more);
const one = Object.fromEntries(Object.entries(PATTERNS.one).map(([k, p]) => [k, rx(p)])), many = Object.fromEntries(Object.entries(PATTERNS.one).map(([k, p]) => [k, rx(p, "g")]));
const totals = PATTERNS.totals.map((p) => rx(p, "g")), numbers = PATTERNS.numbers.map((p) => rx(p, "g")), wholeMoney = new RegExp(`^(?:${PATTERNS.one.MONEY[0]})$`, "i"), monthWords = Object.keys(MONTHS).sort((a, b) => b.length - a.length).join("|");
const count = (text, sign) => text.split(sign).length - 1, value = (iso) => Date.parse(iso + "T00:00:00Z"), days = (a, b) => Math.round((value(a) - value(b)) / DAY), plus = (iso, n) => new Date(value(iso) + n * DAY).toISOString().slice(0, 10);

function makeDate(y, m, d) {
  if (!(y >= 1 && y <= 9999 && m >= 1 && m <= 12 && d >= 1)) return null;
  const iso = `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`, t = Date.parse(iso + "T00:00:00Z");
  return !Number.isNaN(t) && new Date(t).toISOString().slice(0, 10) === iso ? iso : null;
}
function tidy(text) {
  text = text.replace(/\r\n?/g, "\n").replace(/[\u200b-\u200f\u2060\ufeff\u00ad\u034f]/g, "").replace(/\xa0/g, " ");
  return text.split("\n").map((x) => x.replace(/[ \t\u2000-\u200a\u202f\u3000]+/g, " ").trim()).join("\n").replace(/\n{3,}/g, "\n\n").trim();
}
function cents(number) {
  const s = number.replace(/[ ']/g, ""), at = Math.max(s.lastIndexOf("."), s.lastIndexOf(","));
  if (at >= 0 && [1, 2].includes(s.length - at - 1)) return Number(s.slice(0, at).replace(/\D/g, "") || 0) * 100 + Number(s.slice(at + 1).padEnd(2, "0"));
  return Number(s.replace(/\D/g, "") || 0) * 100;
}
function toDate(text, near) {
  const t = text.trim().toLowerCase().replace(/(\d)(?:st|nd|rd|th)\b/g, "$1").replace(/,/g, " ").replace(/ of /g, " ");
  if (/^\d{4}-\d{2}-\d{2}$/.test(t)) return makeDate(...t.split("-").map(Number));
  const parts = t.split(/[\s/.\-]+/).filter(Boolean), names = parts.filter((x) => Object.hasOwn(MONTHS, x)).map((x) => MONTHS[x]), nums = parts.filter((x) => /^\d+$/.test(x)).map(Number), full = (y) => (y < 100 ? y + 2000 : y), year = Number(near.slice(0, 4));
  if (names.length) {
    if (!nums.length) return null;
    const d = makeDate(nums.length < 2 ? year : full(nums[1]), names[0], nums[0]);
    return !d || nums.length > 1 || days(near, d) < 180 ? d : makeDate(year + 1, names[0], nums[0]);
  }
  if (nums.length < 3) return null;
  const both = [[nums[0], nums[1]], [nums[1], nums[0]]].filter(([m, d]) => m <= 12 && d <= 31).map(([m, d]) => makeDate(full(nums[2]), m, d));
  if (!both.length || both.includes(null)) return null;
  const likely = both.filter((d) => days(d, near) >= -31 && days(d, near) <= 120);
  return (likely.length ? likely : both).sort()[0];
}
function ibanOk(text) {
  const s = text.replace(/ /g, "");
  if (s.length < 15 || s.length > 34) return false;
  let rest = 0;
  for (const c of [...s.slice(4) + s.slice(0, 4)].map((x) => String(parseInt(x, 36))).join("")) rest = (rest * 10 + Number(c)) % 97;
  return rest === 1;
}
function sentence(body, at) {
  const start = at ? Math.max(body.lastIndexOf("\n", at - 1) + 1, 0, ...[...body.slice(0, at).matchAll(/[.!?]\s+(?=[A-Z])/g)].map((m) => m.index + m[0].length)) : 0;
  const stop = body.slice(at).search(/[.!?](?=\s+[A-Z]|\s*\n|\s*$)/), line = body.indexOf("\n", at);
  return body.slice(start, Math.min(...(stop >= 0 ? [at + stop + 1] : []), line >= 0 ? line : body.length)).trim();
}
function said(body, start, end) {
  const a = sentence(body, start), b = sentence(body, Math.max(start, end - 1));
  if (a === b || a.includes(b)) return a;
  const whole = body.slice(body.indexOf(a, Math.max(0, start - a.length - 2)), end);
  return !whole.includes("\n\n") && whole.length < 200 ? whole : b;
}
function accounts(body) {
  const found = new Map(), keep = (k, m) => { if (!found.has(k)) found.set(k, [m.index, said(body, m.index, m.index + m[0].length)]); };
  for (const m of body.matchAll(many.IBAN)) if (ibanOk(m[0])) keep(m[0].replace(/ /g, "").slice(-4), m);
  for (const m of body.matchAll(many.ENDING)) keep(m[1], m);
  for (const m of body.matchAll(many.ACCOUNT)) {
    const end = m.index + m[0].length;
    if (!one.THEIRS.test(body.slice(Math.max(0, m.index - 12), end)) && one.BANK.test(body.slice(Math.max(0, m.index - 160), end + 160))) keep(m.groups.n.replace(/\D/g, "").slice(-4), m);
  }
  for (const m of body.matchAll(many.PAY_TO)) keep((m.groups.n || m.groups.m).replace(/\D/g, "").slice(-4), m);
  return [...found].sort((a, b) => a[1][0] - b[1][0]).map(([k, v]) => [k, v[1]]);
}
function amount(body) {
  const all = [...body.matchAll(many.MONEY)].map((m) => ({ at: m.index, end: m.index + m[0].length, c: cents(m.groups.n || m.groups.m), sign: SIGNS[(m.groups.a || m.groups.b).toLowerCase()] })).filter((a) => a.c > 0);
  for (const label of totals) {
    const hits = [], first = label === totals[0];
    for (const lab of body.matchAll(label)) {
      const from = lab.index, to = from + lab[0].length;
      const before = body.slice(Math.max(from ? body.lastIndexOf("\n", from - 1) + 1 : 0, ...all.filter((a) => a.end <= from).map((a) => a.end)), to);
      if (one.SUB.test(before) && !/^\s*\+[^=\n]*=$/.test(before)) continue;
      let hit = all.find((a) => { const between = body.slice(to, Math.max(to, a.at)); return a.at - to >= 0 && a.at - to <= 70 && !between.includes("\n\n") && count(between, "\n") <= 1 && !one.SUB.test(between); });
      if (!hit && first) hit = all.filter((a) => from - a.end >= 0 && from - a.end <= 25 && !body.slice(a.end, from).includes("\n")).pop();
      if (hit) hits.push([hit, from, to]);
    }
    if (hits.length) {
      const [best, from, to] = first ? hits[0] : hits.reduce((a, b) => (b[0].c > a[0].c ? b : a));
      return { c: best.c, sign: best.sign, words: said(body, Math.min(from, best.at), Math.max(to, best.end)), asks: first };
    }
  }
  return new Set(all.map((a) => a.c)).size === 1 ? { c: all[0].c, sign: all[0].sign, words: said(body, all[0].at, all[0].end), asks: false } : null;
}
function number(subject, body) {
  for (const text of [body, subject]) for (const p of numbers) for (const m of text.matchAll(p)) {
    const id = m.groups.id, v = id.replace(/^[.\-/_]+|[.\-/_]+$/g, "");
    if ((toDate(v, "2000-01-01") && /[/.]|\d{4}-\d{2}-\d{2}/.test(v)) || v.length < 2 || wholeMoney.test(v) || /^\d+(?:st|nd|rd|th)$/i.test(v)) continue;
    return [v.toUpperCase(), text === body ? sentence(text, m.index + m[0].length - id.length) : ""];
  }
  return null;
}
function due(body, sent) {
  const pays = /\b(?:pay|paid|payment|transfer|settle|due)\b/i;
  const issued = [...body.matchAll(many.ISSUED)].map((m) => toDate(m.groups.date, sent)).find(Boolean) || sent;
  for (const m of body.matchAll(many.DUE)) {
    const d = toDate(m.groups.date, sent);
    if (d && Math.abs(days(d, sent)) < 400) return [d, said(body, m.index, m.index + m[0].length)];
  }
  for (const m of body.matchAll(/\bby the (\d{1,2})(?:st|nd|rd|th)\b/gi)) if (pays.test(sentence(body, m.index))) {
    const month = Number(m[1]) >= Number(sent.slice(8)) ? sent : plus(sent.slice(0, 8) + "01", 32), d = makeDate(Number(month.slice(0, 4)), Number(month.slice(5, 7)), Number(m[1]));
    if (d) return [d, sentence(body, m.index)];
  }
  for (const m of body.matchAll(many.BY)) {
    const d = toDate(m.groups.date, sent);
    if (d && days(d, sent) >= 0 && days(d, sent) < 200 && /\b(?:pay|paid|payment|remit|transfer|settle|payable|due|wire|send)\b/i.test(sentence(body, m.index))) return [d, sentence(body, m.index)];
  }
  const now = body.match(one.NOW), net = body.match(one.NET);
  if (now) return [sent, sentence(body, now.index)];
  if (net && /\b(net|pay|payable|due|payment|terms|transfer|remit)\b/i.test(sentence(body, net.index))) return [plus(issued, Number(net.groups.a || net.groups.b || net.groups.c || net.groups.d)), sentence(body, net.index)];
  return null;
}
function topic(subject, no) {
  let t = subject.replace(/^(?:\s*(?:re|fwd?|aw)\s*:)+/i, "");
  if (no) t = t.replace(new RegExp(no.replace(/[.*+?^${}()|[\]\\/-]/g, "\\$&"), "gi"), " ");
  t = t.replace(/\b(?:your|new|the|a|an|is|now|available|ready|reminder|overdue|for|from|attached|please find|due|on|payment)\b|\binvoices?\b|\bbills?\b|\bno\b\.?|\bnumber\b|[#:()[\]|]/gi, " ");
  t = t.replace(/\s+/g, " ").replace(/\s+([,.])/g, "$1").replace(/^[ ,.\-–—]+|[ ,.\-–—]+$/g, "");
  return t.length > 2 ? t[0].toUpperCase() + t.slice(1) : PATTERNS.unnamed;
}
const kindOf = (text) => text.toLowerCase().replace(new RegExp(`\\b(?:${monthWords})\\b|\\d+|[^\\p{L}\\p{N}_\\s]`, "gu"), " ").replace(/\s+/g, " ").trim() || "bill";
function read(subject, body, sent) {
  const text = `${subject}\n\n${body}`, head = subject + "\n" + body.slice(0, 1500);
  if (!one.BILL.test(text) && !one.PAID.test(text)) return null;
  const no = number(subject, body), a = amount(body), d = due(body, sent), banks = accounts(body);
  const out = { number: no && no[0], amount_c: a ? a.c : 0, cur: a ? a.sign : "$", due: d && d[0], banks, said: { id: no ? no[1] : "", amount: a ? a.words : "", due: d ? d[1] : "" }, topic: topic(subject, no && no[0]) };
  if (one.PAID.test(head) && !(a && a.asks) && !/\b(?:over|past) ?due\b|\bunpaid\b|\bnot (?:yet )?(?:been )?(?:received|paid)\b/i.test(head)) return a ? { ...out, kind: "paid" } : null;
  if (one.NOT_BILL.test(subject)) return null;
  const strong = /\b(invoice|bill|statement|INV[-/# ]?\d+)\b/i.test(subject);
  if (a && /\b(?:my|our|the|this|an?) (?:\w+ )?(?:invoice|bill)\b.{0,60}\b(?:attached|enclosed|below|for)\b|\b(?:attached|enclosed|here(?:'|’)?s|here is|find)\b.{0,40}\b(?:invoice|bill)\b/i.test(body.slice(0, 1500)) && /\bpa(?:y|id|yment|yable)\b|\bdue\b/i.test(text)) return { ...out, kind: "bill" };
  if (a && (no || d || banks.length) && (strong || /\b(?:invoice|bill)\b.{0,80}\b(?:attached|enclosed|below|due|for|ready|total|number|no\b)|\b(?:amount|balance|total|payment) due\b|\binvoice\s*(?:#|no|number)/is.test(text))) return { ...out, kind: "bill" };
  return strong ? { ...out, kind: "unread" } : null;
}
return { read, tidy, accounts, kindOf, toDate, sentence, changed: (text) => { const m = text.match(one.CHANGED); return m ? sentence(text, m.index) : ""; } };
})();
