"""Text from pictures and scanned PDFs, with the OCR that comes with Windows 10 and 11 (`ocr.ps1`). On other systems it simply finds nothing.

It can misread a digit, so everything read this way is marked, and the page tells the owner to check the numbers.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("ocr.ps1")
KINDS = (".pdf", ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif")
SECONDS = 60


def lines(rows: list[tuple[int, int, int, int, str]]) -> list[str]:
    """Puts words back into lines by their place (left, top, width, height), also on a page that was scanned at a small angle."""
    if not rows:
        return []
    steps = []
    for a, b in zip(rows, rows[1:]):                    # words that follow each other on one line show how much the page is tilted
        dx, dy = b[0] - a[0], (b[1] + b[3] / 2) - (a[1] + a[3] / 2)
        if dx > a[2] and abs(dy) < min(a[3], b[3]) * 0.6:
            steps.append(dy / dx)
    tilt = sorted(steps)[len(steps) // 2] if steps else 0
    words = sorted((y + h / 2 - tilt * x, x, w, h, t) for x, y, w, h, t in rows)
    groups: list[list[tuple]] = []
    for word in words:
        last = groups[-1] if groups else None
        if last and abs(word[0] - sum(g[0] for g in last) / len(last)) < 0.55 * sorted(g[3] for g in last)[len(last) // 2]:
            last.append(word)
        else:
            groups.append([word])
    out = []
    for g in groups:
        text, end = "", None
        for _, x, w, h, t in sorted(g, key=lambda g: g[1]):
            text += ("" if end is None or x - end < 0.22 * h else " ") + t      # "$1" and ",274.40" are one amount
            end = x + w
        out.append(text)
    return out


def text_of(data: bytes, name: str) -> str:
    """The text in one file, or nothing when it cannot be read."""
    kind = Path(name).suffix.lower()
    if sys.platform != "win32" or kind not in KINDS:
        return ""
    fd, path = tempfile.mkstemp(suffix=kind)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        run = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), path], capture_output=True, timeout=SECONDS, creationflags=subprocess.CREATE_NO_WINDOW)
        pages, rows = [], []
        for line in run.stdout.decode("utf-8", "replace").splitlines():
            if line == "--page--":
                pages.append("\n".join(lines(rows)))
                rows = []
            elif len(p := line.split("\t", 4)) == 5:
                rows.append((int(p[0]), int(p[1]), int(p[2]), int(p[3]), p[4]))
        return "\n\n".join(p for p in pages if p)
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    finally:
        Path(path).unlink(missing_ok=True)
