from aiops.corpus import clean_pdf_text


def test_print_headers_are_removed_and_split_words_rejoined():
    raw = ("Page 9 of 57 Fileid: x cation-334/2025/a/xml/cycle04/source 15:44 - 10-Feb-2026\n"
           "The type and rule above prints on all proofs including departmental reproduction proofs. MUST be removed before printing.\n"
           "There are two basic ac-\ncounting methods and a social secur- ity tax.\nSelf-employment tax is 15.3%.")
    out = clean_pdf_text(raw)
    assert "Fileid" not in out and "MUST be removed" not in out
    assert "two basic accounting methods" in out and "social security tax" in out
    assert "Self-employment tax is 15.3%" in out   # real hyphens stay
