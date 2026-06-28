"""Minimal PDF generator (text tables) using only the standard library.

Produces simple but clean tabular reports: a title, column headers, rows,
horizontal rules, and page numbers. Uses the built-in Helvetica fonts so
no font files need to be embedded — every PDF viewer supports them.
"""

from __future__ import annotations

# Page geometry (A4, points)
PAGE_W, PAGE_H = 595, 842
MARGIN = 50
LINE_H = 16

_FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold"}


def _esc(text: str) -> str:
    """Escape a string for a PDF literal; non Latin-1 chars are replaced."""
    out = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    return out.encode("latin-1", "replace").decode("latin-1")


class _Page:
    def __init__(self):
        self.ops: list[str] = []

    def text(self, x: float, y: float, s: str, size: int = 10, bold: bool = False):
        font = "F2" if bold else "F1"
        self.ops.append(f"BT /{font} {size} Tf {x:.1f} {y:.1f} Td ({_esc(s)}) Tj ET")

    def hline(self, x1: float, x2: float, y: float, width: float = 0.5):
        self.ops.append(f"{width} w {x1:.1f} {y:.1f} m {x2:.1f} {y:.1f} l S")

    def content(self) -> bytes:
        return "\n".join(self.ops).encode("latin-1")


class PdfDoc:
    """Accumulates pages and serialises them into a valid PDF file."""

    def __init__(self):
        self.pages: list[_Page] = []

    def add_page(self) -> _Page:
        page = _Page()
        self.pages.append(page)
        return page

    def render(self) -> bytes:
        # Object numbering: 1 catalog, 2 pages tree, 3-4 fonts,
        # then (page, content) pairs.
        objects: dict[int, bytes] = {}
        font_refs = "/F1 3 0 R /F2 4 0 R"
        objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
        objects[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"

        page_ids = []
        next_id = 5
        for page in self.pages:
            page_id, content_id = next_id, next_id + 1
            next_id += 2
            page_ids.append(page_id)
            stream = page.content()
            objects[content_id] = (
                f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
            )
            objects[page_id] = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                f"/Resources << /Font << {font_refs} >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode()

        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()

        buf = bytearray(b"%PDF-1.4\n")
        offsets = {}
        for oid in sorted(objects):
            offsets[oid] = len(buf)
            buf += f"{oid} 0 obj\n".encode() + objects[oid] + b"\nendobj\n"
        xref_pos = len(buf)
        count = max(objects) + 1
        buf += f"xref\n0 {count}\n".encode()
        buf += b"0000000000 65535 f \n"
        for oid in range(1, count):
            buf += f"{offsets[oid]:010d} 00000 n \n".encode()
        buf += (
            f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF"
        ).encode()
        return bytes(buf)


def table_pdf(title: str, subtitle: str, headers: list[str],
              rows: list[list[str]], col_widths: list[float]) -> bytes:
    """Render a paginated table as a PDF. `col_widths` are relative weights."""
    doc = PdfDoc()
    usable = PAGE_W - 2 * MARGIN
    total = sum(col_widths)
    xs = [MARGIN]
    for w in col_widths[:-1]:
        xs.append(xs[-1] + usable * w / total)

    rows_per_page = int((PAGE_H - 2 * MARGIN - 70) / LINE_H)
    chunks = [rows[i:i + rows_per_page] for i in range(0, len(rows), rows_per_page)] or [[]]

    for page_no, chunk in enumerate(chunks, start=1):
        page = doc.add_page()
        y = PAGE_H - MARGIN
        page.text(MARGIN, y, title, size=16, bold=True)
        y -= 18
        if subtitle:
            page.text(MARGIN, y, subtitle, size=10)
            y -= 14
        y -= 8
        for x, h in zip(xs, headers):
            page.text(x, y, h, size=10, bold=True)
        page.hline(MARGIN, PAGE_W - MARGIN, y - 4)
        y -= LINE_H
        for row in chunk:
            for x, cell in zip(xs, row):
                page.text(x, y, str(cell), size=10)
            y -= LINE_H
        page.text(PAGE_W - MARGIN - 60, MARGIN / 2,
                  f"Page {page_no} of {len(chunks)}", size=8)
    return doc.render()
