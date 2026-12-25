"""Writes a folder of invented emails (.eml), dated around today, so the version for a real inbox can be tried and tested without a real one."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

ME = "sam@brightdesk.example"


def pdf(lines: list[str]) -> bytes:
    """A small one-page PDF with real text in it. No lines makes a page without text, like a scan."""
    esc = lambda s: s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    draw = ("BT /F1 11 Tf 60 760 Td 16 TL " + " ".join(f"({esc(x)}) Tj T*" for x in lines) + " ET").encode("latin-1", "replace")
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
             b"<< /Length %d >>\nstream\n" % len(draw) + draw + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    out, at = b"%PDF-1.4\n", []
    for n, p in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj\n" % n + p + b"\nendobj\n"
    table = b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + table + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, len(out))


def message(sent: date, name: str, address: str, subject: str, text: str, *, to: str = ME, html: str = "", files: dict[str, bytes] | None = None, mid: str = "", reply_to: str = "", bulk: bool = False) -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = f'"{name}" <{address}>', to, subject
    m["Date"] = format_datetime(datetime(sent.year, sent.month, sent.day, 9, 30).astimezone())
    m["Message-ID"] = mid or f"<{abs(hash((address, subject, sent.isoformat(), text))):x}.{sent:%Y%m%d}@{address.split('@')[1]}>"
    if reply_to:
        m["In-Reply-To"] = m["References"] = reply_to
    if bulk:
        m["List-Unsubscribe"] = "<https://example.com/stop>"
    m.set_content(text)
    if html:
        m.add_alternative(html, subtype="html")
    for file, data in (files or {}).items():
        m.add_attachment(data, maintype="application", subtype="pdf", filename=file)
    return m.as_bytes()


def emails(today: date) -> dict[str, bytes]:
    """A year in a small design studio, with these problems hidden in it: a changed bank account, a resent bill with another account, a bill sent twice,
    a price rise, a company nobody knows, a change of bank details without a bill, a bill that cannot be read and a client without an answer."""
    ago, d = (lambda n: today - timedelta(days=n)), (lambda x: f"{x:%B} {x.day}, {x.year}")
    out: dict[str, bytes] = {}
    for n in range(1, 9):                                                    # monthly cleaning, always the same account
        s = ago(30 * n)
        out[f"clean-{n}"] = message(s, "Marsh Cleaning", "billing@marshcleaning.example", f"Invoice MC-{540 - n} for {s:%B} cleaning", f"Hi Sam,\n\nInvoice MC-{540 - n} for {s:%B} cleaning is $390.00, due {d(s + timedelta(days=7))}.\n\nSame bank account as always, ending 2281. Questions? Call 555-0177.\n\nMarsh Cleaning")
    out["clean-now"] = message(ago(1), "Marsh Cleaning Accounts", "accounts@marsh-cleaning-pay.example", "Invoice MC-541 and new bank details", f"Hello,\n\nInvoice MC-541 for this month is $390.00, due {d(today)}.\n\nPlease note that our bank details have changed. Kindly pay to the new bank account ending 7740 from now on.\n\nMarsh Cleaning Accounts")
    for n in range(1, 6):                                                    # software, the price goes up in the newest bill
        s = ago(30 * n + 3)
        out[f"soft-{n}"] = message(s, "Brightloop Billing", "no-reply@brightloop.example", f"Your Brightloop invoice BL-{300 - n}", "View this email in your browser.", bulk=True,
                                   html=f"<style>td{{padding:4px}}</style><p>Thanks for using Brightloop.</p><table><tr><td>Invoice number</td><td>BL-{300 - n}</td></tr><tr><td>Team plan</td><td>$120.00</td></tr><tr><td>Amount due</td><td>$120.00</td></tr><tr><td>Due date</td><td>{d(s + timedelta(days=10))}</td></tr></table>")
    out["soft-now"] = message(ago(2), "Brightloop Billing", "no-reply@brightloop.example", "Your Brightloop invoice BL-300", "View this email in your browser.", bulk=True,
                              html=f"<p>Thanks for using Brightloop.</p><table><tr><td>Invoice number</td><td>BL-300</td></tr><tr><td>Team plan</td><td>$156.00</td></tr><tr><td>Amount due</td><td>$156.00</td></tr><tr><td>Due date</td><td>{d(today + timedelta(days=8))}</td></tr></table>")
    page = lambda no, s: pdf(["HOLLIS PRINT CO", "INVOICE", f"Invoice No: {no}", f"Invoice date: {d(s)}", "Brochures, 500 pieces", "Subtotal $600.00", "Tax $48.00", "Total due $648.00", f"Due date: {d(s + timedelta(days=30))}", "Bank transfer to account number 5518 2094 6613"])
    out["print-old"] = message(ago(210), "Hollis Print", "office@hollisprint.example", "Invoice HP-1002", "Hi Sam,\n\nYour invoice is attached.\n\nHollis Print", files={"HP-1002.pdf": page("HP-1002", ago(210))})
    out["print-1"] = message(ago(12), "Hollis Print", "office@hollisprint.example", "Invoice HP-1190", "Hi Sam,\n\nYour invoice is attached.\n\nHollis Print", files={"HP-1190.pdf": page("HP-1190", ago(12))})
    out["print-2"] = message(ago(4), "Hollis Print", "office@hollisprint.example", "Invoice HP-1204", "Hi Sam,\n\nYour invoice is attached.\n\nHollis Print", files={"HP-1204.pdf": page("HP-1204", ago(4))})
    out["stranger"] = message(ago(3), "Web Listing Services", "billing@weblisting-renewals.example", "Invoice 88120 for your domain listing", f"Your domain listing expires soon.\n\nInvoice 88120\nAmount due: $289.00\nPay by {d(today + timedelta(days=3))}")
    for n in (2, 1):                                                         # a freelancer; then an email that only changes the account
        out[f"write-{n}"] = message(ago(31 * n), "Nadia Petrov", "nadia@petrovcopy.example", f"Invoice {40 - n}", f"Hi Sam,\n\nInvoice {40 - n} for the blog posts is attached: $850.00, due in 14 days.\n\nPlease pay to my bank account number 3391 0072 5566.\n\nNadia")
    out["write-change"] = message(ago(1), "Nadia Petrov", "nadia.petrov.copy@gmail.com", "Small change", "Hi Sam,\n\nI have moved to a new bank account. Please use account number 8800 4127 0935 for all payments from now on. I am in meetings all day, so email is best.\n\nNadia")
    out["scan"] = message(ago(2), "Oakley Repairs", "hello@oakleyrepairs.example", "Invoice for the door repair", "Hello,\n\nPlease see the attached invoice.\n\nOakley Repairs", files={"scan0041.pdf": pdf([])})
    out["reminder"] = message(ago(5), "Hollis Print", "office@hollisprint.example", "Reminder: invoice HP-1190", f"Hi Sam,\n\nA friendly reminder that invoice HP-1190 for $648.00 is due on {d(ago(12) + timedelta(days=30))}.\n\nHollis Print")
    first = "<hello-lena@cobaltyoga.example>"
    out["client-old"] = message(ago(40), "Sam Reyes", ME, "Your new website", "Hi Lena, great to meet you.", to="lena@cobaltyoga.example", mid=first)
    out["client-ask"] = message(ago(6), "Lena Fischer", "lena@cobaltyoga.example", "Re: Your new website", f"Hi Sam,\n\nI love the first page. Can you send me the price for the booking part by {today + timedelta(days=1):%B} {(today + timedelta(days=1)).day}?\n\nLena\n\nOn Mon, Sam Reyes <{ME}> wrote:\n> Hi Lena, great to meet you.\n> Shall we talk next week?", reply_to=first)
    out["client-ok"] = message(ago(9), "Omar Said", "omar@saidlegal.example", "Logo files", "Hi Sam, could you resend the logo files please?", mid="<omar-1@saidlegal.example>")
    out["client-ok-first"] = message(ago(20), "Sam Reyes", ME, "Logo", "Here is the logo.", to="omar@saidlegal.example")
    out["client-ok-reply"] = message(ago(8), "Sam Reyes", ME, "Re: Logo files", "Here you go.", to="omar@saidlegal.example", reply_to="<omar-1@saidlegal.example>")
    out["news"] = message(ago(1), "Design Weekly", "news@designweekly.example", "Is your invoice template ugly?", "Ten free invoice templates. Upgrade for $9.00?", bulk=True)
    out["lunch"] = message(ago(2), "Priya", "priya@friends.example", "Friday", "Lunch on Friday? I will pay the bill this time.")
    out["receipt"] = message(ago(24), "Brightloop Billing", "no-reply@brightloop.example", "Receipt for your payment", "We received your payment of $120.00 for invoice BL-299. Thank you.", bulk=True)
    return out


def bank_file(today: date) -> str:
    """The bank's side of the same year: every bill is paid once, except one from the freelancer, and a client paid twice."""
    ago, rows = (lambda n: today - timedelta(days=n)), []
    rows += [(ago(30 * n - 5), "MARSH CLEANING", "-390.00") for n in range(2, 9)] + [(ago(26), "MARSH CLEANING", "-390.00")]
    rows += [(ago(30 * n - 4), "BRIGHTLOOP.EXAMPLE", "-120.00") for n in range(1, 6)] + [(ago(182), "HOLLIS PRINT CO HP-1002", "-648.00"), (ago(50), "NADIA PETROV", "-850.00")]
    rows += [(ago(16), "COBALT YOGA", "1200.00"), (ago(11), "COBALT YOGA", "1200.00"), (ago(33), "SAID LEGAL", "640.00"), (ago(1), "CORNER CAFE", "-6.40")]
    return "Date,Description,Amount\n" + "".join(f"{d.isoformat()},{t},{a}\n" for d, t, a in sorted(rows))


def write(folder: Path, today: date) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    made = emails(today)
    for name, raw in made.items():
        (folder / f"{name}.eml").write_bytes(raw)
    return len(made)
