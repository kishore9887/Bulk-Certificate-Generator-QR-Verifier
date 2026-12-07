"""Pure-Python A4 Landscape PDF Certificate generator with embedded vector QR code."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.qr import QRCode


@dataclass(frozen=True)
class ThemePalette:
    bg: tuple[float, float, float]
    border_outer: tuple[float, float, float]
    border_inner: tuple[float, float, float]
    primary: tuple[float, float, float]
    accent: tuple[float, float, float]
    text_dark: tuple[float, float, float]
    text_muted: tuple[float, float, float]


THEMES: dict[str, ThemePalette] = {
    "classic-gold": ThemePalette(
        bg=(0.992, 0.988, 0.972),
        border_outer=(0.118, 0.161, 0.231),
        border_inner=(0.749, 0.569, 0.212),
        primary=(0.118, 0.161, 0.231),
        accent=(0.749, 0.569, 0.212),
        text_dark=(0.09, 0.11, 0.15),
        text_muted=(0.38, 0.42, 0.48),
    ),
    "modern-indigo": ThemePalette(
        bg=(0.976, 0.980, 0.996),
        border_outer=(0.192, 0.180, 0.506),
        border_inner=(0.388, 0.400, 0.945),
        primary=(0.192, 0.180, 0.506),
        accent=(0.310, 0.275, 0.898),
        text_dark=(0.06, 0.09, 0.16),
        text_muted=(0.35, 0.39, 0.49),
    ),
    "academic-emerald": ThemePalette(
        bg=(0.972, 0.992, 0.984),
        border_outer=(0.024, 0.306, 0.231),
        border_inner=(0.063, 0.725, 0.506),
        primary=(0.024, 0.306, 0.231),
        accent=(0.020, 0.588, 0.412),
        text_dark=(0.07, 0.13, 0.11),
        text_muted=(0.33, 0.43, 0.39),
    ),
}


def _pdf_escape(text: str) -> str:
    # Encode safely to WinAnsi/Latin-1 compatible ASCII representation
    cleaned = text.encode("latin-1", errors="replace").decode("latin-1")
    return cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _estimate_text_width(text: str, font_size: float, bold: bool = False) -> float:
    avg = 0.54 if bold else 0.50
    return len(text) * font_size * avg


def _draw_centered_text(
    cmds: list[str],
    page_w: float,
    y: float,
    text: str,
    font_key: str,
    font_size: float,
    color: tuple[float, float, float],
    max_width: float = 700.0,
) -> None:
    size = font_size
    while size > 9 and _estimate_text_width(text, size, bold=("Bold" in font_key or "F2" in font_key or "F3" in font_key)) > max_width:
        size -= 1.0
    width = _estimate_text_width(text, size, bold=("F2" in font_key or "F3" in font_key))
    x = max(48.0, (page_w - width) / 2.0)
    r, g, b = color
    cmds.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
    cmds.append(f"BT /{font_key} {size:.1f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({_pdf_escape(text)}) Tj ET")


def _draw_left_text(
    cmds: list[str],
    x: float,
    y: float,
    text: str,
    font_key: str,
    font_size: float,
    color: tuple[float, float, float],
) -> None:
    r, g, b = color
    cmds.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
    cmds.append(f"BT /{font_key} {font_size:.1f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({_pdf_escape(text)}) Tj ET")


def generate_certificate_pdf(
    output_path: Path,
    *,
    certificate_id: str,
    recipient_name: str,
    role: str,
    department: str,
    event_title: str,
    organizer_name: str,
    issue_date: str,
    verify_url: str,
    qr_code: QRCode,
    theme_name: str = "classic-gold",
) -> Path:
    """Render an A4 landscape PDF certificate with an embedded vector QR code."""
    palette = THEMES.get(theme_name, THEMES["classic-gold"])
    page_w, page_h = 842.0, 595.0

    cmds: list[str] = []

    # Background fill
    cmds.append(f"{palette.bg[0]:.3f} {palette.bg[1]:.3f} {palette.bg[2]:.3f} rg")
    cmds.append(f"0 0 {page_w:.1f} {page_h:.1f} re f")

    # Outer and inner borders
    cmds.append(f"{palette.border_outer[0]:.3f} {palette.border_outer[1]:.3f} {palette.border_outer[2]:.3f} RG")
    cmds.append("4 w 24 24 794 547 re S")

    cmds.append(f"{palette.border_inner[0]:.3f} {palette.border_inner[1]:.3f} {palette.border_inner[2]:.3f} RG")
    cmds.append("1.5 w 34 34 774 527 re S")

    # Top decorative header bar
    cmds.append(f"{palette.primary[0]:.3f} {palette.primary[1]:.3f} {palette.primary[2]:.3f} rg")
    cmds.append("34 525 774 36 re f")

    # Header bar text
    _draw_centered_text(
        cmds,
        page_w,
        537.0,
        organizer_name.upper(),
        "F2",
        12.5,
        (1.0, 1.0, 1.0),
        max_width=720.0,
    )

    # Corner accents
    cmds.append(f"{palette.accent[0]:.3f} {palette.accent[1]:.3f} {palette.accent[2]:.3f} rg")
    for cx, cy in ((34, 34), (796, 34), (34, 513), (796, 513)):
        cmds.append(f"{cx} {cy} 12 12 re f")

    # Certificate Title
    _draw_centered_text(cmds, page_w, 466.0, "CERTIFICATE OF ACHIEVEMENT", "F3", 28.0, palette.primary)

    # Accent underline
    cmds.append(f"{palette.accent[0]:.3f} {palette.accent[1]:.3f} {palette.accent[2]:.3f} RG")
    cmds.append("2 w 291 452 m 551 452 l S")

    _draw_centered_text(cmds, page_w, 422.0, "THIS IS PROUDLY PRESENTED TO", "F1", 11.5, palette.text_muted)

    # Recipient Name
    _draw_centered_text(cmds, page_w, 366.0, recipient_name, "F3", 34.0, palette.text_dark, max_width=680.0)

    # Subtle name underline
    cmds.append("0.75 w 210 352 m 632 352 l S")

    # Role & Department
    role_line = f"In recognition of contribution as {role}"
    if department:
        role_line += f"  |  {department}"
    _draw_centered_text(cmds, page_w, 322.0, role_line, "F4", 14.0, palette.accent, max_width=700.0)

    # Event Title
    _draw_centered_text(cmds, page_w, 286.0, "for participating in", "F1", 11.5, palette.text_muted)
    _draw_centered_text(cmds, page_w, 254.0, event_title, "F2", 20.0, palette.primary, max_width=700.0)

    # Left metadata & signature block
    _draw_left_text(cmds, 68.0, 148.0, f"Issued On: {issue_date}", "F1", 11.0, palette.text_dark)
    _draw_left_text(cmds, 68.0, 128.0, f"Certificate ID: {certificate_id}", "F5", 10.5, palette.primary)
    _draw_left_text(cmds, 68.0, 108.0, "Verify online at:", "F1", 9.5, palette.text_muted)
    _draw_left_text(cmds, 68.0, 93.0, verify_url[:76], "F5", 8.0, palette.text_muted)

    # Center organizer signature line
    cmds.append(f"{palette.primary[0]:.3f} {palette.primary[1]:.3f} {palette.primary[2]:.3f} RG")
    cmds.append("1 w 345 112 m 525 112 l S")
    _draw_centered_text(cmds, 870.0, 96.0, organizer_name, "F2", 10.5, palette.text_dark, max_width=190.0)
    _draw_centered_text(cmds, 870.0, 82.0, "Authorized Signatory", "F1", 9.0, palette.text_muted, max_width=180.0)

    # Bottom-right vector QR box
    qr_box_size = 114.0
    quiet = 3
    total_modules = qr_code.size + quiet * 2
    mod_pt = qr_box_size / total_modules
    qr_x = 668.0
    qr_y = 74.0

    # White backing & frame
    cmds.append("1 1 1 rg")
    cmds.append(f"{qr_x:.2f} {qr_y:.2f} {qr_box_size:.2f} {qr_box_size:.2f} re f")
    cmds.append(f"{palette.border_inner[0]:.3f} {palette.border_inner[1]:.3f} {palette.border_inner[2]:.3f} RG")
    cmds.append(f"1 w {qr_x:.2f} {qr_y:.2f} {qr_box_size:.2f} {qr_box_size:.2f} re S")

    # Draw dark QR modules (PDF Y grows upward, QR row 0 is at the top)
    cmds.append("0.05 0.08 0.14 rg")
    for r, row in enumerate(qr_code.matrix):
        for c, dark in enumerate(row):
            if dark:
                mx = qr_x + (c + quiet) * mod_pt
                my = qr_y + (qr_code.size + quiet - 1 - r) * mod_pt
                cmds.append(f"{mx:.3f} {my:.3f} {mod_pt + 0.05:.3f} {mod_pt + 0.05:.3f} re f")

    _draw_left_text(cmds, qr_x + 12.0, 59.0, "SCAN QR TO VERIFY", "F2", 8.5, palette.primary)

    stream_data = "\n".join(cmds).encode("latin-1")

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R "
            b"/MediaBox [0 0 842 595] "
            b"/Resources << /Font << "
            b"/F1 4 0 R /F2 5 0 R /F3 6 0 R /F4 7 0 R /F5 8 0 R "
            b">> >> /Contents 9 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
        b"6 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Times-Bold >>\nendobj\n",
        b"7 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Times-Italic >>\nendobj\n",
        b"8 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
        (
            f"9 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("latin-1")
            + stream_data
            + b"\nendstream\nendobj\n"
        ),
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    parts: list[bytes] = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets: list[int] = [0]
    current_offset = len(parts[0])
    for obj in objects:
        offsets.append(current_offset)
        parts.append(obj)
        current_offset += len(obj)

    xref_offset = current_offset
    xref_lines = [f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1")]
    for off in offsets[1:]:
        xref_lines.append(f"{off:010d} 00000 n \n".encode("latin-1"))

    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("latin-1")

    pdf_bytes = b"".join(parts + xref_lines + [trailer])
    output_path.write_bytes(pdf_bytes)
    return output_path
