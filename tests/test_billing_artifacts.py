"""Verify documented Markdown subset, ReportLab story, PDF output, and previews."""

from __future__ import annotations

import importlib.util
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RENDER_PDF_PATH = ROOT / "scripts" / "render_pdf.py"

try:
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.units import inch
    from reportlab.platypus import ListFlowable, PageBreak, Paragraph, Spacer, Table

    SPEC = importlib.util.spec_from_file_location("render_pdf", RENDER_PDF_PATH)
    assert SPEC and SPEC.loader
    render_pdf: Any = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(render_pdf)
    REPORTLAB_AVAILABLE = True
except ImportError:
    render_pdf = None
    REPORTLAB_AVAILABLE = False

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None

try:
    from PIL import Image
except ImportError:
    Image = None

PAGE_ONE_MARKER = "ALPHA_BODY_START"
PAGE_TWO_MARKER = "BETA_PAGE_TWO"

SYNTHETIC_INVOICE_MD = f"""# {PAGE_ONE_MARKER} Services

Summary for Research & Development <stage 1> covering **platform setup**.

## 1. Scope & Line Items

### Phase A <core>

- **Discovery**: scoping & review <phase 1>
- **Delivery**: synthetic milestone artifact

| Item | Qty | Amount |
| --- | --- | --- |
| API & Auth <v2> | 2 | $1,200.00 |
| Support > standard | 1 | $300.00 |

> Draft notice: verify tax & totals <before sending>.

[PAGE_BREAK]

## 2. Payment Terms

{PAGE_TWO_MARKER}: Net 30 due on receipt for **Northwind & Co.**
"""


def make_cfg(*, cover: bool) -> dict[str, Any]:
    return {
        "logo": None,
        "title": "Invoice INV-2026-9001",
        "eyebrow": "Synthetic LLC",
        "doc_type": "INVOICE",
        "subtitle": "Bill To: <b>Northwind Trading Co.</b>",
        "meta": [
            ("INVOICE NO.", "INV-2026-9001"),
            ("DATE", "2026-12-30"),
            ("STATUS", "DRAFT"),
        ],
        "doc_id": "INV-2026-9001",
        "watermark": "BILLING DRAFT",
        "footer": "Synthetic billing draft - verify before use",
        "disclaimer": "Synthetic cover disclaimer for test verification.",
        "cover": cover,
    }


def paragraph_texts(table: Any) -> list[list[str]]:
    return [[cell.text for cell in row] for row in table._cellvalues]


def count_pdf_pages(raw: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page\b", raw))


@unittest.skipUnless(REPORTLAB_AVAILABLE, "reportlab is not installed")
class BillingStoryTests(unittest.TestCase):
    def build_story(self) -> list[Any]:
        pal = render_pdf.palette()
        styles = render_pdf.make_styles(pal)
        available = LETTER[0] - 2 * 0.72 * inch
        return render_pdf.markdown_to_story(SYNTHETIC_INVOICE_MD, styles, available, pal)

    def test_block_ordering_and_types(self) -> None:
        story = self.build_story()
        expected = [
            Paragraph,     # # H1
            Spacer,
            Paragraph,     # Intro paragraph
            Paragraph,     # ## 1. Heading 2
            Paragraph,     # ### Heading 3
            ListFlowable,  # Bullets
            Spacer,
            Table,         # Line-item table
            Spacer,
            Table,         # Callout box
            PageBreak,     # [PAGE_BREAK]
            Paragraph,     # ## 2. Heading 2
            Paragraph,     # Page 2 paragraph
        ]
        self.assertEqual([type(item) for item in story], expected)

    def test_headings_paragraphs_and_bold_content(self) -> None:
        story = self.build_story()
        h1, intro, h2_one, h3 = story[0], story[2], story[3], story[4]
        h2_two, page_two_para = story[11], story[12]

        self.assertEqual(h1.style.name, "Title")
        self.assertIn(PAGE_ONE_MARKER, h1.text)

        self.assertEqual(intro.style.name, "Body")
        self.assertIn("Research &amp; Development &lt;stage 1&gt;", intro.text)
        self.assertIn("<b>platform setup</b>", intro.text)
        self.assertIn("Research & Development <stage 1>", intro.getPlainText())

        self.assertEqual(h2_one.style.name, "Heading2")
        self.assertIn("01", h2_one.text)
        self.assertIn("Scope &amp; Line Items", h2_one.text)

        self.assertEqual(h3.style.name, "Heading3")
        self.assertIn("Phase A &lt;core&gt;", h3.text)
        self.assertIn("Phase A <core>", h3.getPlainText())

        self.assertEqual(h2_two.style.name, "Heading2")
        self.assertIn("02", h2_two.text)
        self.assertIn("Payment Terms", h2_two.text)

        self.assertEqual(page_two_para.style.name, "Body")
        self.assertIn(PAGE_TWO_MARKER, page_two_para.text)
        self.assertIn("<b>Northwind &amp; Co.</b>", page_two_para.text)

    def test_bullets_table_without_separator_and_callout(self) -> None:
        story = self.build_story()
        bullet_list, table, callout = story[5], story[7], story[9]

        bullet_texts = [item._flowables[0].text for item in bullet_list._flowables]
        self.assertEqual(len(bullet_texts), 2)
        self.assertIn("<b>Discovery</b>: scoping &amp; review &lt;phase 1&gt;", bullet_texts[0])
        self.assertIn("<b>Delivery</b>: synthetic milestone artifact", bullet_texts[1])

        rows = paragraph_texts(table)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], ["Item", "Qty", "Amount"])
        self.assertEqual(rows[1], ["API &amp; Auth &lt;v2&gt;", "2", "$1,200.00"])
        self.assertEqual(rows[2], ["Support &gt; standard", "1", "$300.00"])
        for row in rows:
            for cell in row:
                self.assertNotIn("---", cell)

        callout_rows = paragraph_texts(callout)
        self.assertEqual(len(callout_rows), 1)
        self.assertEqual(len(callout_rows[0]), 1)
        self.assertIn("Draft notice: verify tax &amp; totals &lt;before sending&gt;.", callout_rows[0][0])


@unittest.skipUnless(REPORTLAB_AVAILABLE, "reportlab is not installed")
class BillingPdfArtifactTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="billing-artifacts-")
        self.addCleanup(tmp.cleanup)
        self.tmp_dir = Path(tmp.name)

    def test_render_pdf_with_and_without_cover(self) -> None:
        no_cover_pdf = self.tmp_dir / "no_cover.pdf"
        with_cover_pdf = self.tmp_dir / "with_cover.pdf"

        render_pdf.build_pdf(SYNTHETIC_INVOICE_MD, make_cfg(cover=False), no_cover_pdf)
        render_pdf.build_pdf(SYNTHETIC_INVOICE_MD, make_cfg(cover=True), with_cover_pdf)

        for path, expected_pages in ((no_cover_pdf, 2), (with_cover_pdf, 3)):
            self.assertTrue(path.exists())
            raw = path.read_bytes()
            self.assertGreater(len(raw), 1000)
            self.assertTrue(raw.startswith(b"%PDF-"))
            self.assertIn(b"%%EOF", raw[-1024:])
            self.assertIn(b"/Type /Catalog", raw)
            self.assertIn(b"/Type /Pages", raw)
            self.assertEqual(count_pdf_pages(raw), expected_pages)

    @unittest.skipUnless(pdfium is not None, "pypdfium2 is not installed")
    def test_pdfium_page_order_and_cover_page(self) -> None:
        no_cover_pdf = self.tmp_dir / "no_cover.pdf"
        with_cover_pdf = self.tmp_dir / "with_cover.pdf"

        render_pdf.build_pdf(SYNTHETIC_INVOICE_MD, make_cfg(cover=False), no_cover_pdf)
        render_pdf.build_pdf(SYNTHETIC_INVOICE_MD, make_cfg(cover=True), with_cover_pdf)

        doc_no_cover = pdfium.PdfDocument(str(no_cover_pdf))
        try:
            self.assertEqual(len(doc_no_cover), 2)
            nc_texts = [doc_no_cover[i].get_textpage().get_text_range() for i in range(2)]
        finally:
            doc_no_cover.close()

        nc_flat = [t.replace("\r", "").replace("\n", "") for t in nc_texts]
        self.assertIn(PAGE_ONE_MARKER, nc_flat[0])
        self.assertIn("API & Auth <v2>", nc_flat[0])
        self.assertIn("Draft notice: verify tax & totals <before sending>.", nc_flat[0])
        self.assertNotIn(PAGE_TWO_MARKER, nc_flat[0])
        self.assertIn(PAGE_TWO_MARKER, nc_flat[1])
        self.assertIn("Payment Terms", nc_flat[1])
        self.assertNotIn(PAGE_ONE_MARKER, nc_flat[1])

        doc_with_cover = pdfium.PdfDocument(str(with_cover_pdf))
        try:
            self.assertEqual(len(doc_with_cover), 3)
            wc_texts = [doc_with_cover[i].get_textpage().get_text_range() for i in range(3)]
        finally:
            doc_with_cover.close()

        self.assertIn("Northwind Trading Co.", wc_texts[0])
        self.assertIn("Synthetic cover disclaimer", wc_texts[0])
        self.assertNotIn(PAGE_ONE_MARKER, wc_texts[0])
        self.assertNotIn(PAGE_TWO_MARKER, wc_texts[0])
        self.assertIn(PAGE_ONE_MARKER, wc_texts[1])
        self.assertNotIn(PAGE_TWO_MARKER, wc_texts[1])
        self.assertIn(PAGE_TWO_MARKER, wc_texts[2])
        self.assertNotIn(PAGE_ONE_MARKER, wc_texts[2])

    @unittest.skipUnless(pdfium is not None and Image is not None, "pypdfium2 and pillow are required")
    def test_montage_fits_both_body_pages_in_requested_layout(self) -> None:
        no_cover_pdf = self.tmp_dir / "no_cover.pdf"
        render_pdf.build_pdf(SYNTHETIC_INVOICE_MD, make_cfg(cover=False), no_cover_pdf)

        doc = pdfium.PdfDocument(str(no_cover_pdf))
        try:
            self.assertEqual(len(doc), 2)
            pw, ph = doc[0].render(scale=1.0).to_pil().size
        finally:
            doc.close()

        gutter = 26
        border_width = 1
        cell_w = pw + 2 * border_width
        cell_h = ph + 2 * border_width

        side_by_side = self.tmp_dir / "montage_2col.png"
        render_pdf.montage(no_cover_pdf, side_by_side, scale=1.0, cols=2, gutter=gutter)
        with Image.open(side_by_side) as img:
            expected_size = (gutter + 2 * (cell_w + gutter), gutter + (cell_h + gutter))
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.size, expected_size)
            left_tile = img.crop((gutter + border_width, gutter + border_width,
                                  gutter + border_width + pw, gutter + border_width + ph))
            right_x = gutter + (cell_w + gutter) + border_width
            right_tile = img.crop((right_x, gutter + border_width,
                                   right_x + pw, gutter + border_width + ph))
            self.assertTrue(any(lo != hi for lo, hi in left_tile.getextrema()))
            self.assertTrue(any(lo != hi for lo, hi in right_tile.getextrema()))

        stacked = self.tmp_dir / "montage_1col.png"
        render_pdf.montage(no_cover_pdf, stacked, scale=1.0, cols=1, gutter=gutter)
        with Image.open(stacked) as img:
            expected_size = (gutter + (cell_w + gutter), gutter + 2 * (cell_h + gutter))
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.size, expected_size)


if __name__ == "__main__":
    unittest.main()
