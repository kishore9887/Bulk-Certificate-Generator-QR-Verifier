"""Pure-Python ISO/IEC 18004 QR Code encoder (Byte mode, ECC Level M, Versions 1-10)."""

from __future__ import annotations

from dataclasses import dataclass

# Version -> (total_codewords, ecc_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw, remainder_bits)
# Error Correction Level M (15% recovery)
_VERSION_SPECS_M: dict[int, tuple[int, int, int, int, int, int, int]] = {
    1: (26, 10, 1, 16, 0, 0, 0),
    2: (44, 16, 1, 28, 0, 0, 7),
    3: (70, 26, 1, 44, 0, 0, 7),
    4: (100, 18, 2, 32, 0, 0, 7),
    5: (134, 24, 2, 43, 0, 0, 7),
    6: (172, 16, 4, 27, 0, 0, 7),
    7: (196, 18, 4, 31, 0, 0, 0),
    8: (242, 22, 2, 38, 2, 39, 0),
    9: (292, 22, 3, 36, 2, 37, 0),
    10: (346, 26, 4, 43, 1, 44, 0),
}

_ALIGNMENT_POSITIONS: dict[int, list[int]] = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
}

# Precompute GF(256) log/exp tables with primitive polynomial 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ecc_len: int) -> list[int]:
    gen = _rs_generator_poly(ecc_len)
    res = list(data) + [0] * ecc_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data) :]


def _select_version(byte_len: int) -> int:
    for version in range(1, 11):
        _, _, g1_b, g1_d, g2_b, g2_d, _ = _VERSION_SPECS_M[version]
        total_data_cw = g1_b * g1_d + g2_b * g2_d
        char_count_bits = 8 if version <= 9 else 16
        needed_bits = 4 + char_count_bits + byte_len * 8
        if needed_bits <= total_data_cw * 8:
            return version
    raise ValueError(f"Payload too long ({byte_len} bytes) for QR Versions 1-10 ECC-M")


def _encode_data_codewords(payload: bytes, version: int) -> list[int]:
    _, _, g1_b, g1_d, g2_b, g2_d, _ = _VERSION_SPECS_M[version]
    total_data_cw = g1_b * g1_d + g2_b * g2_d
    char_count_bits = 8 if version <= 9 else 16

    bits: list[int] = []

    def append_bits(val: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    # Byte mode indicator = 0100
    append_bits(0b0100, 4)
    append_bits(len(payload), char_count_bits)
    for b in payload:
        append_bits(b, 8)

    capacity_bits = total_data_cw * 8
    terminator = min(4, capacity_bits - len(bits))
    append_bits(0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords: list[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for bit in bits[i : i + 8]:
            byte_val = (byte_val << 1) | bit
        codewords.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(codewords) < total_data_cw:
        codewords.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    return codewords


def _interleave_blocks(data_cw: list[int], version: int) -> list[int]:
    _, ecc_len, g1_b, g1_d, g2_b, g2_d, remainder_bits = _VERSION_SPECS_M[version]
    blocks: list[list[int]] = []
    ecc_blocks: list[list[int]] = []

    offset = 0
    for _ in range(g1_b):
        blk = data_cw[offset : offset + g1_d]
        blocks.append(blk)
        ecc_blocks.append(_rs_remainder(blk, ecc_len))
        offset += g1_d
    for _ in range(g2_b):
        blk = data_cw[offset : offset + g2_d]
        blocks.append(blk)
        ecc_blocks.append(_rs_remainder(blk, ecc_len))
        offset += g2_d

    out_cw: list[int] = []
    max_data_len = max(len(b) for b in blocks)
    for i in range(max_data_len):
        for blk in blocks:
            if i < len(blk):
                out_cw.append(blk[i])
    for i in range(ecc_len):
        for eblk in ecc_blocks:
            out_cw.append(eblk[i])

    out_bits: list[int] = []
    for cw in out_cw:
        for shift in range(7, -1, -1):
            out_bits.append((cw >> shift) & 1)
    out_bits.extend([0] * remainder_bits)
    return out_bits


def _format_bits_m(mask: int) -> int:
    # ECC M = 0b00, 3-bit mask -> 5-bit data
    data = (0b00 << 3) | mask
    rem = data << 10
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= 0x537 << (i - 10)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(version: int) -> int:
    rem = version << 12
    for i in range(17, 11, -1):
        if (rem >> i) & 1:
            rem ^= 0x1F25 << (i - 12)
    return (version << 12) | rem


def _build_base_matrix(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = version * 4 + 17
    modules = [[False] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_fn(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            modules[r][c] = dark
            reserved[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    is_dark = (
                        dr in (0, 6)
                        or dc in (0, 6)
                        or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    set_fn(r, c, is_dark)
                else:
                    set_fn(r, c, False)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        dark = i % 2 == 0
        set_fn(6, i, dark)
        set_fn(i, 6, dark)

    # Alignment patterns
    centers = _ALIGNMENT_POSITIONS[version]
    for cr in centers:
        for cc in centers:
            if reserved[cr][cc]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    is_dark = max(abs(dr), abs(dc)) != 1
                    set_fn(cr + dr, cc + dc, is_dark)

    # Dark module
    set_fn(size - 8, 8, True)

    # Reserve format info areas
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Reserve and write version info for V7+
    if version >= 7:
        vbits = _version_bits(version)
        for i in range(18):
            dark = bool((vbits >> i) & 1)
            a = size - 11 + (i % 3)
            b = i // 3
            set_fn(b, a, dark)
            set_fn(a, b, dark)

    return modules, reserved


def _place_data_bits(
    modules: list[list[bool]],
    reserved: list[list[bool]],
    bits: list[int],
) -> None:
    size = len(modules)
    bit_idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        row_range = range(size - 1, -1, -1) if upward else range(size)
        for row in row_range:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    val = bool(bits[bit_idx]) if bit_idx < len(bits) else False
                    modules[row][c] = val
                    bit_idx += 1
        col -= 2
        upward = not upward


def _mask_condition(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _apply_format_bits(modules: list[list[bool]], mask: int) -> None:
    size = len(modules)
    fbits = _format_bits_m(mask)
    for i in range(15):
        dark = bool((fbits >> i) & 1)
        # Copy 1: around top-left finder
        if i < 6:
            modules[i][8] = dark
        elif i < 8:
            modules[i + 1][8] = dark
        elif i == 8:
            modules[8][7] = dark
        else:
            modules[8][14 - i] = dark

        # Copy 2: bottom-left & top-right
        if i < 8:
            modules[8][size - 1 - i] = dark
        else:
            modules[size - 15 + i][8] = dark


def _penalty_score(modules: list[list[bool]]) -> int:
    size = len(modules)
    score = 0

    # N1: 5+ consecutive same-color modules in row or col
    for r in range(size):
        run_color = modules[r][0]
        run_len = 1
        for c in range(1, size):
            if modules[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color = modules[r][c]
                run_len = 1
        if run_len >= 5:
            score += 3 + (run_len - 5)

    for c in range(size):
        run_color = modules[0][c]
        run_len = 1
        for r in range(1, size):
            if modules[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color = modules[r][c]
                run_len = 1
        if run_len >= 5:
            score += 3 + (run_len - 5)

    # N2: 2x2 blocks of same color
    for r in range(size - 1):
        for c in range(size - 1):
            v = modules[r][c]
            if modules[r][c + 1] == v and modules[r + 1][c] == v and modules[r + 1][c + 1] == v:
                score += 3

    # N3: finder-like 1:1:3:1:1 patterns
    pat1 = (True, False, True, True, True, False, True, False, False, False, False)
    pat2 = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(size):
        row = modules[r]
        for c in range(size - 10):
            sl = tuple(row[c : c + 11])
            if sl == pat1 or sl == pat2:
                score += 40
    for c in range(size):
        for r in range(size - 10):
            sl = tuple(modules[r + k][c] for k in range(11))
            if sl == pat1 or sl == pat2:
                score += 40

    # N4: dark module balance around 50%
    dark_count = sum(1 for r in range(size) for c in range(size) if modules[r][c])
    percent = (dark_count * 100) / (size * size)
    score += int(abs(percent - 50) // 5) * 10
    return score


@dataclass(frozen=True)
class QRCode:
    version: int
    size: int
    mask: int
    matrix: list[list[bool]]

    def to_svg(self, quiet_zone: int = 4, dark_hex: str = "#0f172a") -> str:
        total = self.size + quiet_zone * 2
        rects: list[str] = []
        for r, row in enumerate(self.matrix):
            for c, dark in enumerate(row):
                if dark:
                    rects.append(f'<rect x="{c + quiet_zone}" y="{r + quiet_zone}" width="1" height="1"/>')
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
            f'shape-rendering="crispEdges">'
            f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
            f'<g fill="{dark_hex}">{"".join(rects)}</g>'
            f"</svg>"
        )


def encode_qr(text: str) -> QRCode:
    """Encode UTF-8 text into a scannable QRCode matrix (ECC Level M)."""
    payload = text.encode("utf-8")
    version = _select_version(len(payload))
    data_cw = _encode_data_codewords(payload, version)
    stream_bits = _interleave_blocks(data_cw, version)

    base_modules, reserved = _build_base_matrix(version)
    _place_data_bits(base_modules, reserved, stream_bits)

    size = len(base_modules)
    best_mask = 0
    best_score = 10**9
    best_matrix: list[list[bool]] = []

    for mask in range(8):
        candidate = [row[:] for row in base_modules]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and _mask_condition(mask, r, c):
                    candidate[r][c] = not candidate[r][c]
        _apply_format_bits(candidate, mask)
        score = _penalty_score(candidate)
        if score < best_score:
            best_score = score
            best_mask = mask
            best_matrix = candidate

    return QRCode(version=version, size=size, mask=best_mask, matrix=best_matrix)
