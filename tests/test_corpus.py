import pytest

from aiops.corpus import CorpusError, Doc, chunk_doc, load_corpus, parse_markdown, parse_pdf

GOOD = "---\nid: d1\ntitle: Test Doc\naccess: firm, client:C01\n---\n# Test Doc\n\n## Alpha\n\nFirst fact.\n\n## Beta\n\nSecond fact.\n"


def test_front_matter_is_read():
    doc = parse_markdown(GOOD)
    assert doc.id == "d1" and doc.access == ("firm", "client:C01") and doc.status == "current"


@pytest.mark.parametrize("raw", [
    "# no front matter at all\n\ntext",
    "---\nid: d1\ntitle: T\n---\nbody",                 # access missing
    "---\nid: d1\ntitle: T\naccess:\n---\nbody",        # access empty
    "---\ntitle: T\naccess: firm\n---\nbody",           # id missing
])
def test_a_document_without_an_access_label_is_rejected_not_defaulted(raw):
    with pytest.raises(CorpusError):
        parse_markdown(raw)


def test_chunks_follow_sections_and_keep_access():
    chunks = chunk_doc(parse_markdown(GOOD))
    assert [c.section for c in chunks] == ["Alpha", "Beta"]
    assert all(c.access == ("firm", "client:C01") for c in chunks)
    assert chunks[0].id == "d1#0" and "First fact." in chunks[0].text


def test_long_sections_are_split_without_losing_text():
    body = " ".join(f"Sentence number {i} is here." for i in range(120))
    doc = Doc("d", "T", ("firm",), "current", "", f"## Long\n\n{body}")
    chunks = chunk_doc(doc, max_chars=300)
    assert len(chunks) > 3 and all(len(c.text) <= 300 for c in chunks)
    assert " ".join(c.text.replace("\n", " ") for c in chunks) == body


def test_duplicate_ids_are_rejected(tmp_path):
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text(GOOD, encoding="utf-8")
    with pytest.raises(CorpusError, match="duplicate"):
        load_corpus(tmp_path)


def test_every_real_document_has_a_known_access_tag(chunks, users):
    known = {t for u in users.values() for t in u.tags}
    assert {t for c in chunks for t in c.access} <= known


def test_pdf_text_is_extracted(tmp_path):
    stream = b"BT /F1 12 Tf 72 720 Td (Refunds over 250 need partner approval) Tj ET"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path = tmp_path / "policy.pdf"
    path.write_bytes(out)
    doc = parse_pdf(path, "pdf1", "PDF policy", ("firm",))
    assert "partner approval" in doc.text and doc.access == ("firm",)
    with pytest.raises(CorpusError):
        parse_pdf(path, "pdf1", "PDF policy", ())
