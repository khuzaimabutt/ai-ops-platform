"""Bank files from many kinds of banks must give the same clear lines."""
import pytest

from aiops.bankfile import Bank, BankFileError, amount, parse
from aiops.db import DB

WANT = [("2026-12-02", -39000), ("2026-12-13", 120000)]
FILES = {
    "amount": "Date,Description,Amount,Balance\n12/02/2026,MARSH CLEANING MC-540,-390.00,1000.00\n12/13/2026,COBALT YOGA,1200.00,2200.00\n",
    "debit and credit": "Transaction Date;Details;Debit;Credit;Balance\n02.12.2026;Marsh Cleaning;390,00;;1.000,00\n13.12.2026;Cobalt Yoga;;1.200,00;2.200,00\n",
    "money out": "\ufeffAccount: 12345\nExported on 2026-12-20\n\nDate\tNarrative\tMoney Out\tMoney In\n2 Dec 2026\tMarsh Cleaning\t£390.00\t\n13 Dec 2026\tCobalt Yoga\t\t£1,200.00\n",
    "no names": '"12/02/2026","-390.00","*","","MARSH CLEANING 540"\n"12/13/2026","1200.00","*","","COBALT YOGA DEPOSIT"\n',
    "posted": "Details,Posting Date,Description,Amount,Type,Balance\nDEBIT,12/02/2026,MARSH CLEANING,-390.00,ACH_DEBIT,1000.00\nCREDIT,12/13/2026,COBALT YOGA,1200.00,ACH_CREDIT,2200.00\n",
    "brackets": "Date,Payee,Amount\n2026-12-02,Marsh Cleaning,(390.00)\n2026-12-13,Cobalt Yoga,\"1,200.00\"\n",
}


@pytest.mark.parametrize("name", FILES)
def test_different_banks(name):
    got = parse(FILES[name])
    assert [(x["date"], x["cents"]) for x in got] == WANT and "marsh" in got[0]["text"].lower() and "cobalt" in got[1]["text"].lower()


def test_a_day_that_reads_both_ways_is_settled_by_the_order_of_the_lines():
    got = parse("Date,Description,Amount\n01/12/2026,A,-1.00\n03/12/2026,B,-2.00\n05/12/2026,C,-3.00\n")
    assert [x["date"] for x in got] == ["2026-12-01", "2026-12-03", "2026-12-05"]


def test_the_same_file_twice_adds_nothing_and_two_equal_payments_stay_two():
    bank, two = Bank(DB()), "Date,Description,Amount\n12/02/2026,MARSH,-390.00\n12/02/2026,MARSH,-390.00\n"
    assert bank.add(two) == 2 and bank.add(two) == 0 and len(bank.lines()) == 2


def test_other_files_are_refused():
    for bad in ("", "hello", "Name,Age\nSam,4\n"):
        with pytest.raises(BankFileError):
            parse(bad)
    assert [amount(x) for x in ("-1.50", "(2.00)", "3.00 DR", "$4", "abc", "1.234,56-")] == [-150, -200, -300, 400, None, -123456]


def test_ofx_files_and_a_second_file_of_the_same_account():
    ofx = "OFXHEADER:100\n<OFX><CURDEF>GBP<BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261202120000[0:GMT]<TRNAMT>-390.00<NAME>MARSH &amp; SONS<MEMO>MC-540</STMTTRN>\n<STMTTRN><DTPOSTED>20261213<TRNAMT>1200.00<NAME>COBALT YOGA</STMTTRN></BANKTRANLIST></OFX>"
    got = parse(ofx)
    assert [(x["date"], x["cents"]) for x in got] == WANT and got[0]["text"] == "MARSH & SONS MC-540" and got[0]["cur"] == "£"
    bank = Bank(DB())
    assert bank.add(FILES["amount"]) == 2 and bank.add(ofx) == 0, "the same payments in another format are not new payments"
    assert bank.add("Date,Description,Amount\n12/05/2026,OTHER ACCOUNT,-10.00\n12/06/2026,RENT,-900.00\n") == 2


def test_a_file_without_minus_signs():
    assert [x["cents"] for x in parse("Date,Description,Amount,Type\n12/02/2026,MARSH,390.00,debit\n12/13/2026,COBALT,1200.00,credit\n")] == [-39000, 120000]
    with pytest.raises(BankFileError, match="plus"):
        parse("Date,Description,Amount\n12/02/2026,MARSH,390.00\n12/13/2026,COBALT,1200.00\n")
