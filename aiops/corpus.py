"""Reads documents, insists on an access label for each one, and cuts them into passages."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


class CorpusError(ValueError):
    """A document is malformed. Loading stops instead of guessing, because a guess could expose a private file."""


@dataclass(frozen=True)
class Doc:
    id: str
    title: str
    access: tuple[str, ...]
    status: str
    path: str
    text: str


@dataclass(frozen=True)
class Chunk:
    id: str
    doc_id: str
    title: str
    section: str
    text: str
    access: tuple[str, ...]
    status: str

    @property
    def search_text(self) -> str:
        return f"{self.title}. {self.section}. {self.text}"


_FRONT = re.compile(r"\A\ufeff?---\r?\n(.*?)\r?\n---\r?\n", re.S)
_REQUIRED = ("id", "title", "access")


def parse_markdown(raw: str, path: str = "") -> Doc:
    match = _FRONT.match(raw)
    if not match:
        raise CorpusError(f"{path}: no front matter. Every document needs id, title and access.")
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise CorpusError(f"{path}: cannot read front matter line {line!r}")
        meta[key.strip()] = value.strip()
    missing = [k for k in _REQUIRED if not meta.get(k)]
    if missing:
        raise CorpusError(f"{path}: front matter is missing {', '.join(missing)}")
    access = tuple(t.strip() for t in meta["access"].split(",") if t.strip())
    if not access:
        raise CorpusError(f"{path}: access list is empty")
    return Doc(meta["id"], meta["title"], access, meta.get("status", "current"), path, raw[match.end():].strip())


_PDF_JUNK = re.compile(r"^(Page \d+ of \d+\b.*|Userid:.*|AH XSL/XML.*|The type and rule above prints.*|Fileid:.*|.*Fileid:.*source.*)$")
_HYPHEN_BREAK = re.compile(r"(?<=[a-z])-\s+(?=[a-z])")


def clean_pdf_text(text: str) -> str:
    """Real PDFs carry print-proof headers on every page and split words across lines ("ac- counting"). Remove both."""
    lines = [ln for ln in text.splitlines() if not _PDF_JUNK.match(ln.strip())]
    return _HYPHEN_BREAK.sub("", "\n".join(lines))


def parse_pdf(path: Path, doc_id: str, title: str, access: tuple[str, ...], status: str = "current", clean: bool = True) -> Doc:
    """PDFs carry no front matter, so the caller must say who may read them."""
    from pypdf import PdfReader

    if not access:
        raise CorpusError(f"{path}: a PDF needs an access list")
    pages = [(page.extract_text() or "").strip() for page in PdfReader(str(path)).pages]
    if clean:
        pages = [clean_pdf_text(p).strip() for p in pages]
    body = "\n\n".join(f"## Page {n}\n\n{text}" for n, text in enumerate(pages, 1) if text)
    if not body:
        raise CorpusError(f"{path}: no text found. Scanned PDFs need OCR first.")
    return Doc(doc_id, title, access, status, str(path), body)


def load_corpus(root: Path) -> list[Doc]:
    docs: list[Doc] = []
    for path in sorted(Path(root).rglob("*.md")):
        docs.append(parse_markdown(path.read_text(encoding="utf-8"), str(path)))
    ids = [d.id for d in docs]
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise CorpusError(f"duplicate document ids: {dupes}")
    return docs


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    if len(paragraph) <= max_chars:
        return [paragraph]
    pieces: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
        if current and len(current) + len(sentence) + 1 > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def chunk_doc(doc: Doc, max_chars: int = 900) -> list[Chunk]:
    """One chunk per section when it fits. Longer sections are packed paragraph by paragraph."""
    sections: list[tuple[str, list[str]]] = []
    heading = doc.title
    paragraphs: list[str] = []
    buffer: list[str] = []

    def end_paragraph() -> None:
        if buffer:
            paragraphs.append(" ".join(s.strip() for s in buffer))
            buffer.clear()

    def end_section() -> None:
        end_paragraph()
        if paragraphs:
            sections.append((heading, list(paragraphs)))
        paragraphs.clear()

    for line in doc.text.splitlines():
        if line.startswith("#"):
            end_section()
            text = line.lstrip("#").strip()
            heading = doc.title if text.lower() == doc.title.lower() or not text else text
        elif not line.strip():
            end_paragraph()
        else:
            buffer.append(line)
    end_section()

    chunks: list[Chunk] = []
    for section, paras in sections:
        pieces = [p for para in paras for p in _split_long(para, max_chars)]
        current = ""
        for piece in pieces:
            if current and len(current) + len(piece) + 1 > max_chars:
                chunks.append(_make(doc, section, current, len(chunks)))
                current = piece
            else:
                current = f"{current}\n{piece}".strip()
        if current:
            chunks.append(_make(doc, section, current, len(chunks)))
    return chunks


def _make(doc: Doc, section: str, text: str, n: int) -> Chunk:
    return Chunk(f"{doc.id}#{n}", doc.id, doc.title, section, text, doc.access, doc.status)


def chunk_corpus(docs: list[Doc]) -> list[Chunk]:
    return [c for d in docs for c in chunk_doc(d)]
