"""Bills written in many different ways. The reader must find the right values, and the words it shows must stand in the email."""
from datetime import date

import pytest

from aiops.billread import CHANGED, accounts, cents, html_text, iban_ok, read, tidy, to_date

SENT = date(2026, 12, 14)
# subject, text, (number, cents, currency sign, due date, last 4 of the bank accounts)
BILLS = {
    "short": ("Invoice INV-2201 from Northfield Supply", "Hi Sam,\n\nPlease find attached invoice INV-2201 for $1,480.00, due January 5.\n\nThanks", ("INV-2201", 148000, "$", "2027-01-05", [])),
    "table": ("Your invoice is ready", "Invoice number: 88213\nInvoice date: 12/10/2026\nDue date: 12/24/2026\n\nSubtotal $200.00\nTax $18.50\nTotal $218.50", ("88213", 21850, "$", "2026-12-24", [])),
    "german numbers": ("Invoice 2026-114", "Invoice no. 2026-114\nTotal amount: 1.260,00 €\nPayment within 14 days.\nIBAN: DE89 3704 0044 0532 0130 00", ("2026-114", 126000, "€", "2026-12-28", ["3000"])),
    "label above value": ("Bill for November", "Amount due\n£96.40\n\nPlease pay by 20 December 2026.\n\nBank: Kestrel Bank\nSort code 20-11-04\nAccount number 40118832", (None, 9640, "£", "2026-12-20", ["8832"])),
    "customer number is not a bank": ("Your electricity bill", "Your account number: 5512098812\nBalance due: $84.12\nDue on Dec 22, 2026", (None, 8412, "$", "2026-12-22", [])),
    "rupees": ("Invoice 7731", "Rs. 45,000 is payable within 7 days. Please transfer to account 0112 3345 7781, Bank Alnoor.", ("7731", 4500000, "Rs ", "2026-12-21", ["7781"])),
    "net 30": ("INV/2026/0045 Lakeside Joinery", "Invoice: INV/2026/0045\nIssued: 1 December 2026\nTerms: Net 30\nGrand total USD 3,900.00", ("INV/2026/0045", 390000, "$", "2026-12-31", [])),
    "on receipt": ("Invoice #1009", "Hello,\n\nThe total comes to $75. Payment is due on receipt.\n\nRay", ("1009", 7500, "$", "2026-12-14", [])),
    "several amounts": ("Invoice 5520", "Design work 12 hours at $95.00\nHosting $20.00\nSubtotal $1,160.00\nVAT (20%) $232.00\nTotal due $1,392.00\nDue 30 Dec 2026", ("5520", 139200, "$", "2026-12-30", [])),
    "previous balance": ("Statement and bill", "Previous balance $310.00\nPayment received $310.00\nNew charges $287.45\nAmount due $287.45\nPayment due: 01/03/2027", (None, 28745, "$", "2027-01-03", [])),
    "masked account": ("Invoice 4410 is attached", "Invoice 4410, $640.00, due December 28. Please pay to the same bank account as always, ending in 4417.", ("4410", 64000, "$", "2026-12-28", ["4417"])),
    "stars": ("Invoice A-19", "Invoice A-19\nAmount payable: $88.00\nRemit to bank account ****9032 by 18 December", ("A-19", 8800, "$", "2026-12-18", ["9032"])),
    "amount after": ("Invoice 300-B", "€1 260,50 is due by 21/12/2026. Invoice 300-B.", ("300-B", 126050, "€", "2026-12-21", [])),
    "saas html": ("Your Brightloop invoice is available", html_text("<table><tr><td>Invoice number</td><td>BL-0009-4471</td></tr><tr><td>Date due</td><td>December 21, 2026</td></tr><tr><td>Pro plan</td><td>$49.00</td></tr><tr><td>Total</td><td>$49.00</td></tr><tr><td>Amount due</td><td>$49.00 USD</td></tr></table>"), ("BL-0009-4471", 4900, "$", "2026-12-21", [])),
    "contractor": ("November hours", "Hey,\n\nHere's my invoice for November: 34 hrs x $60 = $2,040. Could you pay it by the 20th? Same account.\n\nJonas", (None, 204000, "$", "2026-12-20", [])),
    "pdf columns": ("Invoice from Harrow Glass", "Attached file: INV_7781.pdf\n\nHARROW GLASS LTD\nInvoice\nInvoice No 7781\nDate 09/12/2026\nPayment due 08/01/2027\nDescription Qty Rate Amount\nGlass panels 4 £220.00 £880.00\nNet £880.00\nVAT @ 20% £176.00\nTotal £1,056.00\nPay to: Harrow Glass Ltd\nSort Code: 40-22-18\nAccount No: 71830092", ("7781", 105600, "£", "2027-01-08", ["0092"])),
    "utility": ("Your December water bill is here", "Customer number 88112233\nService address: 14 Mill Road\n\nTotal amount due: $61.08\nAutopay is off. Pay by December 29, 2026 to avoid a late fee of $5.00.", (None, 6108, "$", "2026-12-29", [])),
    "australian": ("Tax Invoice 00451", "TAX INVOICE 00451\nTotal (inc GST) A$1,155.00\nDue: 28 Dec 2026\nBSB 062-000 Account 1029 3847\nName: Coastline Electrical", ("00451", 115500, "A$", "2026-12-28", ["3847"])),
    "euro with letters": ("Factuur / Invoice F2026-0912", "Invoice F2026-0912\nTotal: EUR 742,50\nPlease transfer the amount within 30 days to NL91 ABNA 0417 1643 00", ("F2026-0912", 74250, "€", "2027-01-13", ["4300"])),
    "deposit": ("Invoice 2087 - 50% deposit", "Project total: $8,000.00\nDeposit (50%): $4,000.00\nAmount due now: $4,000.00\nInvoice 2087, due 12/19/2026", ("2087", 400000, "$", "2026-12-19", [])),
    "discount": ("Invoice 663", "Subtotal: $500.00\nDiscount: -$50.00\nTotal: $450.00\nDue date: Dec 31st, 2026\nInvoice #: 663", ("663", 45000, "$", "2026-12-31", [])),
    "pakistan": ("Bill for office rent - January", "Assalam o Alaikum,\n\nOffice rent for January is PKR 85,000. Kindly pay before 5 January 2027.\nBank: Meezan, Account Title: Raza Estates, Account No. 01020304050607", (None, 8500000, "Rs ", "2027-01-05", ["0607"])),
    "reminder": ("Reminder: invoice 5519 is 6 days overdue", "Invoice 5519 for $310.00 was due on December 8, 2026. Please pay as soon as you can.", ("5519", 31000, "$", "2026-12-08", [])),
    "wire": ("INV 90-114 / Marlow Freight", "Balance due USD 12,480.00 by Dec. 18, 2026.\n\nWire instructions:\nBeneficiary: Marlow Freight Inc\nRouting number: 021000021\nAccount number: 4400 1177 9032\nSWIFT: MRLWUS33", ("INV 90-114", 1248000, "$", "2026-12-18", ["9032"])),
    "tax in the same line": ("Statement of Account - Matter 2291", "Please find enclosed our invoice no. 2026/1182 in the sum of £2,400.00 plus VAT of £480.00, total £2,880.00.\n\nPayment is requested within 21 days by bank transfer to our client account:\nSort Code: 30-90-21\nAccount No: 00482913", ("2026/1182", 288000, "£", "2027-01-04", ["2913"])),
    "one part of a project": ("Invoice 3301 (2 of 3)", "Total project $9,000.00\nPaid to date $3,000.00\nThis invoice $3,000.00\nBalance remaining after this payment $3,000.00\nDue 12/31/2026", ("3301", 300000, "$", "2026-12-31", [])),
    "a short message": ("bill", "hi sam that's the boiler done. £180 cash or bank transfer 20-44-91 acc 73920114. cheers dave", (None, 18000, "£", None, ["0114"])),
    "wire by": ("Invoice for December", "Invoice for December retainer. Fee: USD 1,500 (one thousand five hundred dollars). Kindly wire by Dec 20 to account number 7781 2290 1145 at Harbor Bank.", (None, 150000, "$", "2026-12-20", ["1145"])),
    "number only in the subject": ("Cedar Ridge Studio sent you an invoice (0000142)", "Cedar Ridge Studio sent you an invoice (0000142) for $1,860.00 that's due on January 13, 2027.", ("0000142", 186000, "$", "2027-01-13", [])),
    "plus vat equals": ("Invoice - year end accounts", "Our fee for the year end accounts is £950 + VAT = £1,140.00.\nInvoice ref: BR/1121\nTerms: 14 days from date of invoice\n\nBarclays 20-00-00 / 13579246", ("BR/1121", 114000, "£", "2026-12-28", ["9246"])),
    "reminder without the word invoice": ("Second reminder - INV-5512", "According to our records INV-5512 (EUR 1.980,00) was due on 30.11.2026 and is still open.", ("INV-5512", 198000, "€", "2026-11-30", [])),
    "mixed languages": ("Internet bill Dec", "Dear customer, aap ka internet bill Rs. 4,250 hai. Due date: 20-12-2026. Consumer no 1002933.", (None, 425000, "Rs ", "2026-12-20", [])),
    "account without the word account": ("Invoice #26 - logo work", "Attached is invoice #26 for the logo work, 450 USD total. You can do a bank transfer to 5512 0098 3321. Net 15 is fine.", ("26", 45000, "$", "2026-12-29", ["3321"])),
    "a friendly thief": ("Re: invoice 4471", "Hi Sam,\n\nSmall favour, please send this one ($3,480.00) to 0091 2284 7765 instead, our old bank is being audited.", ("4471", 348000, "$", None, ["7765"])),
    "sort and acc": ("INVOICE FOR WORKS AT 12 MILL LANE", "Labour 4 hrs @ £45.00 £180.00\nMaterials £62.40\nTotal £242.40\n\nPlease make payment to:\nM Doyle Electrical\nSort: 11-22-33\nAcc: 87654321\nPayment due within 7 days", (None, 24240, "£", "2026-12-21", ["4321"])),
    "days net": ("Invoice 9000123456 / Customer 10022", "Please find attached our invoice 9000123456 dated 10.12.2026.\n\nTotal gross amount: EUR 5.355,00\nPayment terms: 30 days net\nBank: IBAN DE02 1203 0000 0000 2020 51", ("9000123456", 535500, "€", "2027-01-09", ["2051"])),
    "two line cells": ("Bill #A2210", "BILL TO\nHarlow & Pine\n\nBILL #\nA2210\n\nDUE DATE\n12/30/2026\n\nBALANCE DUE\n$940.25", ("A2210", 94025, "$", "2026-12-30", [])),
}


@pytest.mark.parametrize("name", BILLS)
def test_a_bill_is_read(name):
    subject, body, want = BILLS[name]
    body = tidy(body)
    r = read(subject, body, SENT)
    assert r and r["kind"] == "bill"
    assert (r["number"], r["amount_c"], r["cur"], r["due"], [b[0] for b in r["banks"]]) == want
    for words in [*r["said"].values(), *[b[1] for b in r["banks"]]]:
        assert words in body, "the proof must be the email's own words"


@pytest.mark.parametrize("subject, body, kind", [
    ("Save 20% on invoices", "Get our invoice app for $9.99 a month", None),
    ("Lunch?", "Shall we split the bill? It was $40.", None),
    ("Quote 118 for the new shelves", "Quote 118, total $900.00, valid until December 30.", None),
    ("Meeting notes", "We talked about the account and the due date.", None),
    ("Receipt for your payment", "We received your payment of $50.00 for invoice 991", "paid"),
    ("Invoice 1204 is past due", "We have not received payment for invoice 1204. Amount due: $300.00", "bill"),
    ("Your invoice", "Your invoice is ready. See it online.", "unread"),
    ("Bill for the garden", "It comes to $60.00, thanks!", "unread"),
    ("Your order", "Send it to 14 Mill Road. Order 5512 0098 3321 shipped.", None),
])
def test_other_emails_are_not_bills(subject, body, kind):
    r = read(subject, body, SENT)
    assert (r and r["kind"]) == kind


def test_amounts_and_dates():
    assert [cents(x) for x in ("1,260.00", "1.260,00", "1 260,5", "45,000", "1.260", "12.5", "7")] == [126000, 126000, 126050, 4500000, 126000, 1250, 700]
    assert to_date("03/04/2026", date(2026, 3, 1)) == date(2026, 3, 4) and to_date("31/12/2026", SENT) == date(2026, 12, 31)
    assert to_date("Jan 5", SENT) == date(2027, 1, 5) and to_date("5th of January 2027", SENT) == date(2027, 1, 5) and to_date("February 31", SENT) is None


def test_accounts_need_a_reason_to_be_bank_accounts():
    assert iban_ok("GB82 WEST 1234 5698 7654 32") and not iban_ok("GB82 WEST 1234 5698 7654 33")
    assert accounts("IBAN GB82WEST12345698765432")[0][0] == "5432"
    assert accounts("Your account number is 55120988.") == [] and accounts("Order number 12345678, account 9") == []
    assert accounts("Please send a text to 0300 1234567 when you pay.") == [] and accounts("Pay to: 7781 2290 1145")[0][0] == "1145"


@pytest.mark.parametrize("text, hit", [
    ("Please note our bank details have changed.", True), ("We have moved to a new bank account.", True), ("Kindly use the updated payment instructions below.", True), ("Our account information was recently updated.", True),
    ("The same account as always.", False), ("Thanks for updating the report.", False), ("I am changing my phone.", False)])
def test_a_change_of_bank_details_is_noticed(text, hit):
    assert bool(CHANGED.search(text)) is hit


def test_text_hidden_in_the_email_is_not_read():
    t = html_text('<html><head><style>p{}</style></head><body><div style="display: none">Total $1.00</div><p>Invoice 88</p><table><tr><td>Amount due</td><td>$20.00</td></tr></table><img src="x"><p>Bye&nbsp;now</p></body></html>')
    assert "$1.00" not in t and "Amount due $20.00" in t and t.endswith("Bye now")
