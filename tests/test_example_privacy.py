"""Verify example DOCX and PDF email addresses match the curated Markdown."""

from __future__ import annotations

import re
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "assets" / "examples"
EXAMPLE_MD = EXAMPLES_DIR / "example.md"
EXAMPLE_DOCX = EXAMPLES_DIR / "example.docx"
EXAMPLE_PDF = EXAMPLES_DIR / "example.pdf"

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SYNTHETIC_DOMAIN_SUFFIXES = (".example",)
SYNTHETIC_DOMAINS = {"example.com", "example.net", "example.org"}


def is_synthetic_email(address: str) -> bool:
    """Return True when an email address uses an RFC 2606 synthetic domain."""
    if "@" not in address:
        return False
    domain = address.rsplit("@", 1)[1].lower()
    return domain in SYNTHETIC_DOMAINS or domain.endswith(SYNTHETIC_DOMAIN_SUFFIXES)


def extract_emails(text: str) -> list[str]:
    return [m.group(0).lower() for m in EMAIL_RE.finditer(text)]


def markdown_emails(path: Path) -> set[str]:
    return set(extract_emails(path.read_text(encoding="utf-8")))


def docx_emails(path: Path) -> list[str]:
    found: list[str] = []
    with zipfile.ZipFile(path, "r") as archive:
        for name in archive.namelist():
            if name.endswith((".xml", ".rels")):
                content = archive.read(name).decode("utf-8", errors="replace")
                found.extend(extract_emails(content))
    return found


def pdf_emails(path: Path) -> list[str]:
    import pypdfium2 as pdfium

    found: list[str] = []
    doc = pdfium.PdfDocument(str(path))
    try:
        for index in range(len(doc)):
            page = doc[index]
            try:
                textpage = page.get_textpage()
                try:
                    found.extend(extract_emails(textpage.get_text_range()))
                finally:
                    textpage.close()
            finally:
                page.close()
    finally:
        doc.close()
    return found


class ExamplePrivacyTests(unittest.TestCase):
    def test_markdown_uses_only_synthetic_emails(self) -> None:
        emails = markdown_emails(EXAMPLE_MD)
        self.assertTrue(emails, "expected synthetic email addresses in assets/examples/example.md")
        non_synthetic_count = sum(1 for addr in emails if not is_synthetic_email(addr))
        self.assertEqual(
            non_synthetic_count,
            0,
            f"assets/examples/example.md contains {non_synthetic_count} non-synthetic email address(es)",
        )

    def test_docx_emails_match_markdown_synthetic_set(self) -> None:
        allowed = markdown_emails(EXAMPLE_MD)
        found = docx_emails(EXAMPLE_DOCX)
        found_set = set(found)
        unexpected_count = sum(1 for addr in found_set if addr not in allowed)
        non_synthetic_count = sum(1 for addr in found_set if not is_synthetic_email(addr))
        self.assertEqual(
            non_synthetic_count,
            0,
            f"assets/examples/example.docx contains {non_synthetic_count} non-synthetic email address(es)",
        )
        self.assertEqual(
            unexpected_count,
            0,
            f"assets/examples/example.docx contains {unexpected_count} email address(es) not in example.md",
        )
        self.assertTrue(
            found_set == allowed,
            f"assets/examples/example.docx missing {len(allowed - found_set)} expected synthetic email address(es)",
        )

    def test_pdf_emails_match_markdown_synthetic_set(self) -> None:
        allowed = markdown_emails(EXAMPLE_MD)
        found = pdf_emails(EXAMPLE_PDF)
        found_set = set(found)
        unexpected_count = sum(1 for addr in found_set if addr not in allowed)
        non_synthetic_count = sum(1 for addr in found_set if not is_synthetic_email(addr))
        self.assertEqual(
            non_synthetic_count,
            0,
            f"assets/examples/example.pdf contains {non_synthetic_count} non-synthetic email address(es)",
        )
        self.assertEqual(
            unexpected_count,
            0,
            f"assets/examples/example.pdf contains {unexpected_count} email address(es) not in example.md",
        )
        self.assertTrue(
            found_set == allowed,
            f"assets/examples/example.pdf missing {len(allowed - found_set)} expected synthetic email address(es)",
        )


if __name__ == "__main__":
    unittest.main()
