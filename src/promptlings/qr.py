"""A small QR code encoder (byte mode, versions 1-10, error correction L or M).

Enough for URLs up to ~200 characters, which is what ``promptlings gui --lan``
needs to put its address on a phone. ``terminal(text)`` draws the code with
half-block characters, two modules per character cell.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

Matrix = List[List[bool]]

# (ec codewords per block, [(block count, data codewords per block), ...]) per version
_BLOCKS = {
    "L": {1: (7, [(1, 19)]), 2: (10, [(1, 34)]), 3: (15, [(1, 55)]), 4: (20, [(1, 80)]),
          5: (26, [(1, 108)]), 6: (18, [(2, 68)]), 7: (20, [(2, 78)]), 8: (24, [(2, 97)]),
          9: (30, [(2, 116)]), 10: (18, [(2, 68), (2, 69)])},
    "M": {1: (10, [(1, 16)]), 2: (16, [(1, 28)]), 3: (26, [(1, 44)]), 4: (18, [(2, 32)]),
          5: (24, [(2, 43)]), 6: (16, [(4, 27)]), 7: (18, [(4, 31)]), 8: (22, [(2, 38), (2, 39)]),
          9: (22, [(3, 36), (2, 37)]), 10: (26, [(4, 43), (1, 44)])},
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
          7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
_ECL_BITS = {"L": 0b01, "M": 0b00}

# ---- Reed-Solomon over GF(256) ------------------------------------------------

_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _mul(coef, _EXP[i])
        poly = nxt
    return poly


def _rs_remainder(data: Sequence[int], degree: int) -> List[int]:
    gen = _rs_generator(degree)
    rem = list(data) + [0] * degree
    for i in range(len(data)):
        factor = rem[i]
        if factor:
            for j in range(1, len(gen)):
                rem[i + j] ^= _mul(gen[j], factor)
    return rem[len(data):]


# ---- data encoding ------------------------------------------------------------


def _capacity(version: int, ecl: str) -> int:
    return sum(n * size for n, size in _BLOCKS[ecl][version][1])


def _codewords(data: bytes, version: int, ecl: str) -> List[int]:
    count_bits = 8 if version < 10 else 16
    bits: List[int] = []

    def put(value: int, n: int) -> None:
        bits.extend((value >> (n - 1 - i)) & 1 for i in range(n))

    put(0b0100, 4)
    put(len(data), count_bits)
    for byte in data:
        put(byte, 8)
    total = _capacity(version, ecl) * 8
    put(0, min(4, total - len(bits)))
    bits.extend([0] * (-len(bits) % 8))
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    while len(words) < total // 8:
        words.append(pad[(len(words) - len(bits) // 8) % 2])
    return words


def _interleave(words: List[int], version: int, ecl: str) -> List[int]:
    ec_len, groups = _BLOCKS[ecl][version]
    blocks, pos = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(words[pos:pos + size])
            pos += size
    ecs = [_rs_remainder(b, ec_len) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out.extend(b[i] for b in blocks if i < len(b))
    for i in range(ec_len):
        out.extend(e[i] for e in ecs)
    return out


# ---- matrix -------------------------------------------------------------------


def _bch(value: int, poly: int, bits: int) -> int:
    v = value << bits
    top = poly.bit_length() - 1
    while v.bit_length() > top:
        v ^= poly << (v.bit_length() - poly.bit_length())
    return (value << bits) | v


class _Grid:
    def __init__(self, version: int):
        self.n = 17 + 4 * version
        self.m: List[List[Optional[bool]]] = [[None] * self.n for _ in range(self.n)]
        self.reserved = [[False] * self.n for _ in range(self.n)]

    def set(self, x: int, y: int, dark: bool, reserve: bool = True) -> None:
        self.m[y][x] = dark
        if reserve:
            self.reserved[y][x] = True


def _function_patterns(g: _Grid, version: int) -> None:
    n = g.n
    for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):  # finders + separators
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < n and 0 <= y < n:
                    d = max(abs(dx), abs(dy))
                    g.set(x, y, d <= 1 or d == 3)  # 3x3 core, light ring, dark ring, light separator
    for i in range(8, n - 8):  # timing
        g.set(i, 6, i % 2 == 0)
        g.set(6, i, i % 2 == 0)
    pos = _ALIGN[version]
    corners = {(pos[0], pos[0]), (pos[0], pos[-1]), (pos[-1], pos[0])} if pos else set()
    for ay in pos:
        for ax in pos:
            if (ax, ay) in corners:  # those would overlap the finder patterns
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    g.set(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
    for i in range(9):  # format areas (filled later)
        if not g.reserved[8][i]:
            g.set(i, 8, False)
        if not g.reserved[i][8]:
            g.set(8, i, False)
    for i in range(8):
        g.set(n - 1 - i, 8, False)
        g.set(8, n - 1 - i, False)
    g.set(8, n - 8, True)  # dark module
    if version >= 7:
        for i in range(18):
            g.set(n - 11 + i % 3, i // 3, False)
            g.set(i // 3, n - 11 + i % 3, False)


def _place_data(g: _Grid, data: List[int]) -> None:
    bits = [(byte >> (7 - i)) & 1 for byte in data for i in range(8)]
    idx, n = 0, g.n
    upward = True
    x = n - 1
    while x > 0:
        if x == 6:
            x -= 1
        rows = range(n - 1, -1, -1) if upward else range(n)
        for y in rows:
            for col in (x, x - 1):
                if not g.reserved[y][col]:
                    g.m[y][col] = bool(bits[idx]) if idx < len(bits) else False
                    idx += 1
        upward = not upward
        x -= 2


_MASKS = [
    lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0, lambda x, y: (y // 2 + x // 3) % 2 == 0,
    lambda x, y: (x * y) % 2 + (x * y) % 3 == 0, lambda x, y: ((x * y) % 2 + (x * y) % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + (x * y) % 3) % 2 == 0,
]


def _apply(g: _Grid, mask: int, ecl: str, version: int) -> Matrix:
    n = g.n
    m = [[bool(g.m[y][x]) ^ (not g.reserved[y][x] and _MASKS[mask](x, y)) for x in range(n)] for y in range(n)]
    fmt = _bch((_ECL_BITS[ecl] << 3) | mask, 0x537, 10) ^ 0x5412
    for i in range(15):
        bit = bool((fmt >> i) & 1)
        # around the top-left finder
        if i < 6:
            m[i][8] = bit
        elif i < 8:
            m[i + 1][8] = bit
        else:
            m[8][14 - i if i > 8 else 7] = bit
        # split copy: bottom-left column and top-right row
        if i < 8:
            m[8][n - 1 - i] = bit
        else:
            m[n - 15 + i][8] = bit
    m[n - 8][8] = True
    if version >= 7:
        info = _bch(version, 0x1F25, 12)
        for i in range(18):
            bit = bool((info >> i) & 1)
            m[i // 3][n - 11 + i % 3] = bit
            m[n - 11 + i % 3][i // 3] = bit
    return m


def _penalty(m: Matrix) -> int:
    n, score = len(m), 0
    for lines in (m, [list(col) for col in zip(*m)]):
        for line in lines:
            run = 1
            for i in range(1, n + 1):
                if i < n and line[i] == line[i - 1]:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run = 1
            pattern = (True, False, True, True, True, False, True)
            for i in range(n - 6):
                if tuple(line[i:i + 7]) == pattern:
                    before = line[max(0, i - 4):i]
                    after = line[i + 7:i + 11]
                    if (len(before) == 4 and not any(before)) or (len(after) == 4 and not any(after)):
                        score += 40
    for y in range(n - 1):
        for x in range(n - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark = sum(map(sum, m))
    score += abs(dark * 20 - n * n * 10) // (n * n) * 10
    return score


def encode(text: str, ecl: str = "M") -> Matrix:
    """The QR matrix (True = dark) for ``text``; picks the smallest version that fits."""
    data = text.encode("utf-8")
    for version in range(1, 11):
        overhead = 4 + (8 if version < 10 else 16)
        if len(data) * 8 + overhead <= _capacity(version, ecl) * 8:
            break
    else:
        raise ValueError(f"text too long for a version-10 QR code ({len(data)} bytes)")
    grid = _Grid(version)
    _function_patterns(grid, version)
    _place_data(grid, _interleave(_codewords(data, version, ecl), version, ecl))
    candidates = [_apply(grid, mask, ecl, version) for mask in range(8)]
    return min(candidates, key=_penalty)


def terminal(text: str, ecl: str = "M", quiet: int = 2, color: bool = True) -> str:
    """The code drawn with half blocks, two modules per character cell.

    With ``color`` it is black on white via ANSI codes, which scans on any terminal theme.
    Without, light modules are drawn as text, which suits the usual dark terminal themes.
    """
    m = encode(text, ecl)
    n = len(m) + 2 * quiet
    padded = [[False] * n for _ in range(quiet)]
    padded += [[False] * quiet + row + [False] * quiet for row in m]
    padded += [[False] * n for _ in range(quiet + 1)]
    # glyph per (top dark, bottom dark): with color the glyph paints dark modules,
    # without color it paints light ones
    dark_ink = {(False, False): " ", (True, False): "▀", (False, True): "▄", (True, True): "█"}
    light_ink = {(False, False): "█", (False, True): "▀", (True, False): "▄", (True, True): " "}
    ink = dark_ink if color else light_ink
    lines = []
    for y in range(0, n - 1, 2):
        row = "".join(ink[(padded[y][x], padded[y + 1][x])] for x in range(n))
        lines.append(f"\x1b[38;2;0;0;0;48;2;255;255;255m{row}\x1b[0m" if color else row)
    return "\n".join(lines)


def svg(text: str, ecl: str = "M", quiet: int = 4) -> str:
    """The code as a standalone SVG (black on white, crisp at any size)."""
    m = encode(text, ecl)
    n = len(m) + 2 * quiet
    path = "".join(f"M{x + quiet},{y + quiet}h1v1h-1z" for y, row in enumerate(m) for x, dark in enumerate(row) if dark)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="#fff"/><path d="{path}" fill="#000"/></svg>')


def modules(text: str, ecl: str = "M") -> Tuple[int, Matrix]:
    m = encode(text, ecl)
    return len(m), m
