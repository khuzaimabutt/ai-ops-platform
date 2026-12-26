"""A QR code, so a phone's camera can open the page. Only what is needed here: plain text up to 106 letters, error level M, versions 1 to 6.

`tests/test_qr.py` compares it with codes made by another, well-known program.
"""
from __future__ import annotations

ROOM = {1: (16, 10, 1), 2: (28, 16, 1), 3: (44, 26, 1), 4: (64, 18, 2), 5: (86, 24, 2), 6: (108, 16, 4)}      # version: (bytes of data, correction bytes in each block, blocks)
MASKS = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
         lambda r, c: r * c % 2 + r * c % 3 == 0, lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0, lambda r, c: (r * c % 3 + (r + c) % 2) % 2 == 0]
EXP = [1]
for _ in range(254):
    EXP.append(EXP[-1] * 2 ^ (0x11D if EXP[-1] > 127 else 0))
LOG = {v: k for k, v in enumerate(EXP)}


def _times(a: int, b: int) -> int:
    return EXP[(LOG[a] + LOG[b]) % 255] if a and b else 0


def _correction(data: list[int], n: int) -> list[int]:
    by, rest = [1], [*data, *[0] * n]
    for i in range(n):
        by = [x ^ _times(y, EXP[i]) for x, y in zip([*by, 0], [0, *by])]
    for i in range(len(data)):
        first = rest[i]
        for j, g in enumerate(by):
            rest[i + j] ^= _times(g, first)
    return rest[-n:]


def _bytes(text: bytes, version: int) -> list[int]:
    room, extra, blocks = ROOM[version]
    bits = f"0100{len(text):08b}" + "".join(f"{b:08b}" for b in text)
    bits += "0" * min(4, room * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [0xEC, 0x11] * room
    size = room // blocks
    parts = [data[:room][n * size:(n + 1) * size] for n in range(blocks)]
    return [b for row in zip(*parts) for b in row] + [b for row in zip(*(_correction(p, extra) for p in parts)) for b in row]


def _frame(version: int) -> list[list[bool | None]]:
    """The fixed parts. None is where the data goes."""
    n = 17 + 4 * version
    m: list[list[bool | None]] = [[None] * n for _ in range(n)]
    for top, left in ((0, 0), (0, n - 7), (n - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= top + r < n and 0 <= left + c < n:
                    m[top + r][left + c] = max(abs(r - 3), abs(c - 3)) not in (2, 4)
    if version > 1:
        for r in range(-2, 3):
            for c in range(-2, 3):
                m[n - 7 + r][n - 7 + c] = max(abs(r), abs(c)) != 1
    for i in range(8, n - 8):
        m[6][i] = m[i][6] = i % 2 == 0
    return m


def _notes(m: list[list[bool | None]], mask: int) -> None:
    """Writes the error level and the mask next to the corners, twice."""
    n, value = len(m), mask << 10                      # level M is 00
    for i in range(14, 9, -1):
        if value >> i & 1:
            value ^= 0x537 << i - 10
    value = (mask << 10 | value) ^ 0x5412
    for i in range(15):
        on = bool(value >> i & 1)
        m[i if i < 6 else i + 1 if i < 8 else n - 15 + i][8] = on
        m[8][n - 1 - i if i < 8 else 7 if i == 8 else 14 - i] = on
    m[n - 8][8] = True


def _penalty(m: list[list[bool]]) -> int:
    n, out = len(m), 0
    for line in (*m, *zip(*m)):
        run = 0
        for i, v in enumerate(line):
            run = run + 1 if i and v == line[i - 1] else 1
            out += 3 if run == 5 else 1 if run > 5 else 0
        s = "".join("1" if v else "0" for v in line)
        out += 40 * sum(s.startswith(("10111010000", "00001011101"), i) for i in range(n - 10))
    out += 3 * sum(m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1] for r in range(n - 1) for c in range(n - 1))
    return out + 10 * int(abs(sum(map(sum, m)) * 20 / (n * n) - 10))


def rows(text: str, mask: int | None = None) -> list[str]:
    """The code as lines of 1 (dark) and 0 (light), without the empty edge around it."""
    data = text.encode("utf-8")
    version = next((v for v, (room, _, _) in ROOM.items() if len(data) + 2 <= room), None)
    if not version:
        raise ValueError("This text is too long for the code.")
    if mask is None:
        return min((rows(text, k) for k in range(8)), key=lambda one: _penalty([[x == "1" for x in line] for line in one]))
    m = _frame(version)
    n, stream = len(m), (b >> i & 1 for b in _bytes(data, version) for i in range(7, -1, -1))
    _notes(m, mask)
    up = True
    for right in (*range(n - 1, 6, -2), 5, 3, 1):
        for r in range(n - 1, -1, -1) if up else range(n):
            for c in (right, right - 1):
                if m[r][c] is None:
                    m[r][c] = bool(next(stream, 0)) != MASKS[mask](r, c)
        up = not up
    return ["".join("1" if v else "0" for v in line) for line in m]
