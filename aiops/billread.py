"""Reads a bill out of an ordinary email: its number, amount, due date and bank account, with the exact words each one came from.

No AI: every value is found by a pattern, and a value that is not clearly there is left empty instead of guessed. The trade-off is that an
unusual layout can be missed, so `read` also says when an email looks like a bill that it could not read.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from html.parser import HTMLParser

UNNAMED = "Not named in the email"
MONTHS = {m: n for n, names in enumerate(("january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul", "august aug", "september sept sep", "october oct", "november nov", "december dec"), 1) for m in names.split()}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
SIGNS = {"us$": "$", "usd": "$", "$": "$", "£": "£", "gbp": "£", "€": "€", "eur": "€", "rs": "Rs ", "rs.": "Rs ", "pkr": "Rs ", "inr": "₹", "₹": "₹", "a$": "A$", "aud": "A$", "c$": "C$", "cad": "C$", "aed": "AED ", "sar": "SAR "}
_SIGN = r"US\$|A\$|C\$|\$|£|€|₹|\b(?:USD|GBP|EUR|PKR|INR|AUD|CAD|AED|SAR)\b|\bRs\.?(?=\s?\d)"
_NUM = r"\d{1,3}(?:[,.' ]\d{3})+(?:[.,]\d{1,2})?(?!\d)|\d+(?:[.,]\d{1,2})?(?![\d,.]*\d)"
MONEY = re.compile(rf"(?P<a>{_SIGN})\s?(?P<n>{_NUM})|(?P<m>{_NUM})\s?(?P<b>€|£|USD|GBP|EUR|PKR|INR|AUD|CAD|AED|SAR)(?![A-Za-z])", re.I)

BILL = re.compile(r"\b(invoice|bill|amount due|balance due|payment due|total due|statement of account|INV[-/# ]?\d+)\b", re.I)
PAID = re.compile(r"\b(payment (?:was |has been )?(?:received|successful|confirmed)|we(?:'|’)?(?: ha)?ve received your payment|thank(?:s| you) for your payment|receipt (?:for|from)|your receipt|payment receipt|paid in full|has been paid|amount paid)\b", re.I)
NOT_BILL = re.compile(r"\b(quote|quotation|estimate|proposal|pro[- ]?forma|purchase order|credit note|remittance advice)\b", re.I)
CHANGED = re.compile(r"(?:\b(?:new|changed|updated?|different|revised|switched|moved|changing)\b[^.!?]{0,60}\b(?:bank(?:ing)?|account|iban|payment|remittance) (?:details?|information|account|number|instructions)\b"
                     r"|\b(?:bank(?:ing)?|account|payment|remittance) (?:details?|information|account|number|instructions)\b[^.!?]{0,50}\b(?:have|has|had|are|is|been)?\s*(?:recently )?(?:changed|updated|new|moved|different)\b|\bnew bank\b|\bchanged banks?\b)", re.I)

_TOTALS = [re.compile(p, re.I) for p in (r"\b(?:total|amount|balance|payment) (?:now )?(?:due|payable|owing|outstanding)\b|\bplease pay\b|\bamount to pay\b|\bdue now\b", rf"\bthis (?:invoice|bill|payment|instal?lment)\b(?=\s*:?\s*(?:{_SIGN})\s?\d)", r"\bgrand total\b|\binvoice total\b|\btotal amount\b|\binvoice amount\b|(?<=[\d )])=(?= ?\S)", r"\btotal\b(?! (?:hours|tax|vat|discount|project|contract|budget|price of))", r"\bamount\b|\binvoice\b|\bbill\b|\bfor\b")]
_SUB = re.compile(r"\bsub-?\s?total\b|\btax\b|\bvat\b|\bgst\b|\bdiscount\b|\bsave\b|\bcredit\b|\bprevious\b|\blast (?:month|bill|payment)\b|\blate fee\b", re.I)
_ID = r"(?P<id>(?=[A-Z0-9/._-]*\d)[A-Z0-9][A-Z0-9/._-]{1,24})"
_NUMBER = [re.compile(p, re.I) for p in (
    rf"\b(?:invoice|bill|inv)\s*(?:no\b\.?|number|num\b\.?|id|ref(?:erence)?|#|№)\s*(?:is\b)?\s*[:#]?\s*{_ID}",
    rf"\b(?:invoice|bill)\s*[:#(]?\s*{_ID}",
    rf"\b(?:reference|ref|document)\s*(?:no\b\.?|number|#)?\s*[:#]\s*{_ID}",
    r"(?P<id>\bINV[-/ ]?\d[A-Z0-9/-]{0,20})")]
_D = rf"(?P<date>\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}[/.]\d{{1,2}}[/.]\d{{2,4}}|\d{{1,2}}-\d{{1,2}}-\d{{4}}|\d{{1,2}}[/-](?:{_MON})[/-]\d{{2,4}}|(?:{_MON})\.? \d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?|\d{{1,2}}(?:st|nd|rd|th)?(?: of)? (?:{_MON})\.?(?:,? \d{{4}})?)"
_WEEKDAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day,? )?"
_DUE = re.compile(rf"\b(?:due(?: date)?|payable|pay(?:ment)?(?: is)?(?: due)?|to be paid|settle(?:d)?)\s*(?:by|on|before|date|is|:|-|no later than|\s)*\s*{_WEEKDAY}(?:the )?{_D}", re.I)
_BY = re.compile(rf"\b(?:by|before|no later than|on or before)\s+{_WEEKDAY}(?:the )?{_D}", re.I)
_NET = re.compile(r"\bnet[ -]?(?P<a>\d{1,3})\b|\b(?P<d>\d{1,3}) days net\b|\b(?:within|in) (?P<b>\d{1,3}) days\b|\b(?P<c>\d{1,3}) days? (?:from|after|of) (?:the )?(?:invoice|receipt|date)", re.I)
_NOW = re.compile(r"\bdue (?:up)?on receipt\b|\bpayable (?:up)?on receipt\b|\bdue (?:immediately|today)\b", re.I)
_ISSUED = re.compile(rf"\b(?:invoice date|date of issue|issued?(?: on| date)?|bill date|dated?)\s*[:\s]\s*{_WEEKDAY}{_D}", re.I)
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
_ENDING = re.compile(r"\b(?:account|a/c|iban)\b[^.\n]{0,40}?\bending(?: in| with)?:? ?[*x•.]*(\d{4})\b", re.I)
_ACCOUNT = re.compile(r"\b(?:account|a/c|acct|acc)\.?\s*(?:number|no\b\.?|num\b\.?|#)?\s*(?:is\b|now\b|:|-|#|\s)*\s*(?P<n>[*xX•]{2,}[ -]?\d{4}|\d(?:[ -]?\d){5,17})(?!\d)", re.I)
_PAY_TO = re.compile(r"\b(?:transfer|pay|paid|wire|send|remit|deposit)\b(?:(?!\b(?:text|sms|call|whatsapp|fax|phone|mobile|photo|copy)\b)(?:[^.\n]|\.\d)){0,40}?\b(?:to|into)\b:?\s*(?P<n>\d(?:[ -]?\d){7,19})(?!\d)|\b\d{2}[- ]\d{2}[- ]\d{2}\b[^\w\n]{1,6}(?P<m>\d{8})\b", re.I)      # "transfer to 5512 0098 3321", and a British sort code with its account
_BANK = re.compile(r"\b(?:bank(?:ing)?|iban|sort(?: code)?|routing|swift|bic|bsb|ifsc|beneficiary|wire|ach|transfer|remit(?:tance)?|account name|account holder|pay (?:in)?to)\b", re.I)
_THEIRS = re.compile(r"\b(?:your|customer|client|member|utility)\s+(?:account|a/c)", re.I)


def tidy(text: str) -> str:
    """Plain lines with single spaces; an empty line separates paragraphs."""
    text = re.sub(r"[\u200b-\u200f\u2060\ufeff\u00ad\u034f]", "", text.replace("\r\n", "\n").replace("\r", "\n")).replace("\xa0", " ")
    lines = [re.sub(r"[ \t\u2000-\u200a\u202f\u3000]+", " ", x).strip() for x in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


class _Html(HTMLParser):
    BLOCK = {"p", "div", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "section", "article", "header", "footer"}
    VOID = {"br", "img", "hr", "input", "meta", "link", "area", "base", "col", "source", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "").replace(" ", "").lower() for k, v in attrs}
        if self.skip or tag in ("script", "style", "head", "title") or "display:none" in a.get("style", "") or "hidden" in a:
            if tag not in self.VOID:
                self.skip.append(tag)              # text nobody can see in the email is not used as proof
            return
        if tag in ("br", "tr", "li"):
            self.out.append("\n")
        elif tag in self.BLOCK:
            self.out.append("\n\n")
        elif tag in ("td", "th"):
            self.out.append(" ")

    def handle_endtag(self, tag):
        if self.skip:
            if tag in self.skip:
                while self.skip and self.skip.pop() != tag:
                    pass
        elif tag in self.BLOCK:
            self.out.append("\n\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def html_text(html: str) -> str:
    p = _Html()
    p.feed(html)
    p.close()
    return tidy("".join(p.out))


def cents(number: str) -> int:
    """1,260.00 and 1.260,00 are the same amount. A last group of three digits is thousands, not cents."""
    s = re.sub(r"[ ']", "", number)
    at = max(s.rfind("."), s.rfind(","))
    if at >= 0 and len(s) - at - 1 in (1, 2):
        whole, part = re.sub(r"\D", "", s[:at]), s[at + 1:].ljust(2, "0")
    else:
        whole, part = re.sub(r"\D", "", s), "00"
    return int(whole or 0) * 100 + int(part)


def money_in(text: str) -> list[tuple[int, str, int]]:
    """Every amount in the text: cents, currency sign, position."""
    return [(cents(m["n"] or m["m"]), SIGNS[(m["a"] or m["b"]).lower()], m.start()) for m in MONEY.finditer(text)]


def to_date(text: str, near: date) -> date | None:
    """`near` is the day the email was sent: it settles a missing year, and 03/04 when both readings are possible."""
    t = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", text.strip().lower()).replace(",", " ").replace(" of ", " ")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
            return date.fromisoformat(t)
        parts = [x for x in re.split(r"[\s/.\-]+", t) if x]
        names = [MONTHS[x] for x in parts if x in MONTHS]
        nums = [int(x) for x in parts if x.isdigit()]
        if names:
            years = [near.year] if len(nums) < 2 else [nums[1] + (2000 if nums[1] < 100 else 0)]
            d = date(years[0], names[0], nums[0])
            return d if len(nums) > 1 or (near - d).days < 180 else date(near.year + 1, names[0], nums[0])      # "January 5" written in December
        year = nums[2] + (2000 if nums[2] < 100 else 0)
        both = [date(year, m, d) for m, d in ((nums[0], nums[1]), (nums[1], nums[0])) if m <= 12 and d <= 31]
        likely = [d for d in both if -31 <= (d - near).days <= 120] or both
        return min(likely)                             # when it stays unclear, the earlier day is the safe one
    except (ValueError, IndexError):
        return None


def iban_ok(text: str) -> bool:
    s = text.replace(" ", "")
    return 15 <= len(s) <= 34 and int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def sentence(body: str, at: int) -> str:
    """The sentence or line around a position, exactly as it stands in the text."""
    start = max(body.rfind("\n", 0, at) + 1, *(m.end() for m in re.finditer(r"[.!?]\s+(?=[A-Z])", body[:at])), 0) if at else 0
    ends = [m.start() + 1 for m in [re.search(r"[.!?](?=\s+[A-Z]|\s*\n|\s*$)", body[at:])] if m]
    line = body.find("\n", at)
    end = min([at + e for e in ends] + [line if line >= 0 else len(body)])
    return body[start:end].strip()


def said(body: str, start: int, end: int) -> str:
    """The words from a label to its value: one sentence, or two lines when the value stands below its label."""
    a, b = sentence(body, start), sentence(body, max(start, end - 1))
    if a == b or b in a:
        return a
    whole = body[body.find(a, max(0, start - len(a) - 2)):end]
    return whole if whole in body and "\n\n" not in whole and len(whole) < 200 else b


def accounts(body: str) -> list[tuple[str, str]]:
    """Bank accounts named in the text as (last 4 characters, exact words). A customer number at a power company is not a bank account."""
    found: dict[str, tuple[int, str]] = {}
    for m in _IBAN.finditer(body):
        if iban_ok(m.group()):
            found.setdefault(m.group().replace(" ", "")[-4:], (m.start(), said(body, m.start(), m.end())))
    for m in _ENDING.finditer(body):
        found.setdefault(m.group(1), (m.start(), said(body, m.start(), m.end())))
    for m in _ACCOUNT.finditer(body):
        near = body[max(0, m.start() - 160):m.end() + 160]
        if _THEIRS.search(body[max(0, m.start() - 12):m.end()]) or not _BANK.search(near):
            continue
        found.setdefault(re.sub(r"\D", "", m["n"])[-4:], (m.start(), said(body, m.start(), m.end())))
    for m in _PAY_TO.finditer(body):
        found.setdefault(re.sub(r"\D", "", m["n"] or m["m"])[-4:], (m.start(), said(body, m.start(), m.end())))
    return [(k, v[1]) for k, v in sorted(found.items(), key=lambda x: x[1][0])]


def _amount(body: str) -> tuple[int, str, str, bool] | None:
    """The amount to pay: the one next to the strongest label. Without a label it needs to be the only amount in the text.
    The last value says if the label asks for money ("amount due"), which a receipt never does."""
    amounts = [(m, cents(m["n"] or m["m"]), SIGNS[(m["a"] or m["b"]).lower()]) for m in MONEY.finditer(body)]
    amounts = [a for a in amounts if a[1] > 0]
    for label in _TOTALS:
        hits = []
        for lab in label.finditer(body):
            start = max([body.rfind("\n", 0, lab.start()) + 1] + [a[0].end() for a in amounts if a[0].end() <= lab.start()])
            if _SUB.search(body[start:lab.end()]) and not re.fullmatch(r"\s*\+[^=\n]*=", body[start:lab.end()]):      # "£950 + VAT =" and "VAT of £480.00, total" lead to a total
                continue
            after = next((a for a in amounts if 0 <= a[0].start() - lab.end() <= 70 and "\n\n" not in body[lab.end():a[0].start()] and body.count("\n", lab.end(), a[0].start()) <= 1 and not _SUB.search(body[lab.end():a[0].start()])), None)
            if after is None and label is _TOTALS[0]:              # "$480.00 is due on ..."
                before = [a for a in amounts if 0 <= lab.start() - a[0].end() <= 25 and "\n" not in body[a[0].end():lab.start()]]
                after = before[-1] if before else None
            if after:
                hits.append((after, lab))
        if hits:
            best, lab = max(hits, key=lambda h: h[0][1]) if label is not _TOTALS[0] else hits[0]
            return best[1], best[2], said(body, min(lab.start(), best[0].start()), max(lab.end(), best[0].end())), label is _TOTALS[0]
    if len({a[1] for a in amounts}) == 1:
        m, c, sign = amounts[0]
        return c, sign, said(body, m.start(), m.end()), False
    return None


def _number(subject: str, body: str) -> tuple[str, str] | None:
    for text in (body, subject):
        for p in _NUMBER:
            for m in p.finditer(text):
                value = m["id"].strip(".-/_")
                if to_date(value, date(2000, 1, 1)) and re.search(r"[/.]|\d{4}-\d{2}-\d{2}", value) or len(value) < 2 or MONEY.fullmatch(value) or re.fullmatch(r"\d+(?:st|nd|rd|th)", value, re.I):
                    continue
                return value.upper(), sentence(text, m.start("id")) if text is body else ""
    return None


def _due(body: str, sent: date) -> tuple[date, str] | None:
    issued = next((d for m in _ISSUED.finditer(body) if (d := to_date(m["date"], sent))), sent)
    for m in _DUE.finditer(body):
        d = to_date(m["date"], sent)
        if d and -400 < (d - sent).days < 400:
            return d, said(body, m.start(), m.end())
    for m in re.finditer(r"\bby the (\d{1,2})(?:st|nd|rd|th)\b", body, re.I):
        if re.search(r"\b(?:pay|paid|payment|transfer|settle|due)\b", sentence(body, m.start()), re.I):
            month = sent if int(m[1]) >= sent.day else sent.replace(day=1) + timedelta(days=32)      # "by the 20th" is the next 20th
            if d := to_date(f"{int(m[1])} {list(MONTHS)[[*MONTHS.values()].index(month.month)]} {month.year}", sent):
                return d, sentence(body, m.start())
    for m in _BY.finditer(body):
        d = to_date(m["date"], sent)
        if d and 0 <= (d - sent).days < 200 and re.search(r"\b(?:pay|paid|payment|remit|transfer|settle|payable|due|wire|send)\b", sentence(body, m.start()), re.I):
            return d, sentence(body, m.start())
    if m := _NOW.search(body):
        return sent, sentence(body, m.start())
    if (m := _NET.search(body)) and re.search(r"\b(net|pay|payable|due|payment|terms|transfer|remit)\b", sentence(body, m.start()), re.I):
        return issued + timedelta(days=int(m["a"] or m["b"] or m["c"] or m["d"])), sentence(body, m.start())
    return None


def topic(subject: str, number: str | None) -> str:
    """What the bill is for, from the subject: "Invoice CL-880, printer lease" becomes "Printer lease"."""
    t = re.sub(r"^(?:\s*(?:re|fwd?|aw)\s*:)+", "", subject, flags=re.I)
    if number:
        t = re.sub(re.escape(number), " ", t, flags=re.I)
    t = re.sub(r"\b(?:your|new|the|a|an|is|now|available|ready|reminder|overdue|for|from|attached|please find|due|on|payment)\b|\binvoices?\b|\bbills?\b|\bno\b\.?|\bnumber\b|[#:()\[\]|]", " ", t, flags=re.I)
    t = re.sub(r"\s+([,.])", r"\1", re.sub(r"\s+", " ", t)).strip(" ,.-–—")
    return t[:1].upper() + t[1:] if len(t) > 2 else UNNAMED


def kind_of(topic_text: str) -> str:
    """The topic without months and numbers, so the July and August bills for the same thing can be compared."""
    return re.sub(r"\s+", " ", re.sub(rf"\b(?:{_MON})\b|\d+|[^\w\s]", " ", topic_text.lower())).strip() or "bill"


def read(subject: str, body: str, sent: date) -> dict | None:
    """What an email says about a bill. `kind` is bill, paid (a receipt) or unread (looks like a bill, but too little was found in it)."""
    text = f"{subject}\n\n{body}"
    if not BILL.search(text) and not PAID.search(text):
        return None
    head = subject + "\n" + body[:1500]
    number, amount, due, banks = _number(subject, body), _amount(body), _due(body, sent), accounts(body)
    out = {"number": number[0] if number else None, "amount_c": amount[0] if amount else 0, "cur": amount[1] if amount else "$", "due": due[0].isoformat() if due else None, "banks": banks,
           "said": {"id": number[1] if number else "", "amount": amount[2] if amount else "", "due": due[1] if due else ""}, "topic": topic(subject, number[0] if number else None)}
    if PAID.search(head) and not (amount and amount[3]) and not re.search(r"\b(?:over|past) ?due\b|\bunpaid\b|\bnot (?:yet )?(?:been )?(?:received|paid)\b", head, re.I):
        return {**out, "kind": "paid"} if amount else None
    if NOT_BILL.search(subject):
        return None
    strong = bool(re.search(r"\b(invoice|bill|statement|INV[-/# ]?\d+)\b", subject, re.I))
    if amount and re.search(r"\b(?:my|our|the|this|an?) (?:\w+ )?(?:invoice|bill)\b.{0,60}\b(?:attached|enclosed|below|for)\b|\b(?:attached|enclosed|here(?:'|’)?s|here is|find)\b.{0,40}\b(?:invoice|bill)\b", body[:1500], re.I) and re.search(r"\bpa(?:y|id|yment|yable)\b|\bdue\b", text, re.I):
        return {**out, "kind": "bill"}
    if amount and (number or due or banks) and (strong or re.search(r"\b(?:invoice|bill)\b.{0,80}\b(?:attached|enclosed|below|due|for|ready|total|number|no\b)|\b(?:amount|balance|total|payment) due\b|\binvoice\s*(?:#|no|number)", text, re.I | re.S)):
        return {**out, "kind": "bill"}
    return {**out, "kind": "unread"} if strong else None      # with an amount, but nothing that makes it a bill for sure
