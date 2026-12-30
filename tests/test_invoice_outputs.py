"""Integration tests for scripts/render_invoice.py output and PDF renderer handoff."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("render_invoice", REPO_ROOT / "scripts" / "render_invoice.py")
assert SPEC and SPEC.loader
render_invoice = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(render_invoice)


class InvoiceOutputIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp_dir = Path(temp.name)
        self.root = self.temp_dir / "workspace"
        self.bundled_logo = self.root / "assets" / "logo.png"
        self.bundled_logo.parent.mkdir(parents=True, exist_ok=True)
        self.bundled_logo.write_bytes(b"synthetic-logo")

        self.build_calls: list[tuple[str, dict[str, Any], Path]] = []
        self.montage_calls: list[tuple[Path, Path]] = []

        fake_render_pdf = types.ModuleType("render_pdf")
        fake_render_pdf.build_pdf = self._record_build_pdf  # type: ignore[attr-defined]
        fake_render_pdf.montage = self._record_montage  # type: ignore[attr-defined]

        orig_root = render_invoice.ROOT
        orig_argv = sys.argv[:]
        orig_sys_path = sys.path[:]
        had_render_pdf = "render_pdf" in sys.modules
        orig_render_pdf = sys.modules.get("render_pdf")

        def restore_state() -> None:
            render_invoice.ROOT = orig_root
            sys.argv[:] = orig_argv
            sys.path[:] = orig_sys_path
            if had_render_pdf:
                sys.modules["render_pdf"] = orig_render_pdf  # type: ignore[assignment]
            else:
                sys.modules.pop("render_pdf", None)

        self.addCleanup(restore_state)
        render_invoice.ROOT = self.root
        sys.modules["render_pdf"] = fake_render_pdf

    def _record_build_pdf(self, markdown_text: str, cfg: dict[str, Any], out_pdf: Path) -> None:
        self.build_calls.append((markdown_text, dict(cfg), out_pdf))

    def _record_montage(self, pdf_path: Path, png_path: Path) -> None:
        self.montage_calls.append((pdf_path, png_path))

    def _run_main(self, argv: list[str]) -> tuple[int, str, str]:
        sys.argv[:] = ["render_invoice.py", *argv]
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = render_invoice.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_default_output_logo_and_draft_safeguards(self) -> None:
        code, stdout, stderr = self._run_main([
            "--template", "milestone-invoice",
            "--var", "milestone_name=Phase 1 Kickoff",
            "--var", "amount_due=$1,250.00",
        ])

        self.assertEqual(code, 0)
        self.assertEqual(len(self.build_calls), 1)
        self.assertEqual(self.montage_calls, [])

        rendered, cfg, out_pdf = self.build_calls[0]
        expected_pdf = self.root / "output" / "milestone-invoice.pdf"
        self.assertEqual(out_pdf, expected_pdf)
        self.assertTrue(expected_pdf.parent.is_dir())
        self.assertIn(f"PDF: {expected_pdf}", stderr)
        self.assertEqual(rendered, stdout.strip())
        self.assertIn("Phase 1 Kickoff", rendered)
        self.assertIn("$1,250.00", rendered)

        self.assertEqual(cfg["logo"], self.bundled_logo)
        self.assertEqual(cfg["eyebrow"], "CompleteTech LLC")
        self.assertEqual(cfg["title"], "Milestone Invoice")
        self.assertEqual(cfg["doc_type"], "SERVICES INVOICE")
        self.assertEqual(cfg["subtitle"], "")
        self.assertEqual(cfg["meta"], [("REFERENCE", "MILESTONE-INVOICE"), ("DATE", date.today().isoformat())])
        self.assertEqual(cfg["doc_id"], "MILESTONE-INVOICE")
        self.assertEqual(cfg["watermark"], "BILLING DRAFT")
        self.assertEqual(cfg["footer"], "CompleteTech LLC - billing draft only - verify before use")
        self.assertEqual(
            cfg["disclaimer"],
            "Billing draft generated from provided facts. Verify client, contract, tax, payment, and approval details before use.",
        )
        self.assertTrue(cfg["cover"])

    def test_default_doc_type_labels(self) -> None:
        cases = [
            ("partial-payment-receipt-invoice", "PAYMENT RECEIPT"),
            ("paid-in-full-receipt", "PAID-IN-FULL RECEIPT"),
            ("credit-memo", "CREDIT MEMO"),
            ("refund-memo", "REFUND MEMO"),
            ("voided-invoice-notice", "VOIDED INVOICE NOTICE"),
            ("pro-forma-invoice", "PRO FORMA INVOICE"),
            ("milestone-invoice", "SERVICES INVOICE"),
            ("late-fee-invoice", "FEE INVOICE"),
        ]
        for template_id, expected_label in cases:
            with self.subTest(template_id=template_id):
                self.build_calls.clear()
                self.montage_calls.clear()
                code, _, _ = self._run_main(["--template", template_id])
                self.assertEqual(code, 0)
                self.assertEqual(len(self.build_calls), 1)
                self.assertEqual(self.build_calls[0][1]["doc_type"], expected_label)
                self.assertEqual(self.montage_calls, [])

    def test_custom_options_metadata_local_logo_and_no_cover(self) -> None:
        local_logo = self.temp_dir / "branding" / "client-logo.png"
        local_logo.parent.mkdir(parents=True, exist_ok=True)
        local_logo.write_bytes(b"local-logo")
        custom_pdf = self.temp_dir / "custom-out" / "phase-2.pdf"

        code, _, stderr = self._run_main([
            "--template", "milestone-invoice",
            "--var", "milestone_name=Phase 2 Delivery",
            "--var", "invoice_number=INV-2026-042",
            "--title", "Phase 2 Milestone Billing",
            "--doc-type", "CUSTOM BILLING DRAFT",
            "--subtitle", "Prepared for <b>Northwind Labs</b>",
            "--meta", "INVOICE=INV-2026-042",
            "--meta", "CONTRACT=SOW-900",
            "--meta", "TERMS=Net 30",
            "--logo", str(local_logo),
            "--watermark", "",
            "--footer", "Custom draft footer",
            "--no-cover",
            "--out", str(custom_pdf),
        ])

        self.assertEqual(code, 0)
        self.assertEqual(len(self.build_calls), 1)
        self.assertEqual(self.montage_calls, [])

        rendered, cfg, out_pdf = self.build_calls[0]
        self.assertEqual(out_pdf, custom_pdf)
        self.assertTrue(custom_pdf.parent.is_dir())
        self.assertIn(f"PDF: {custom_pdf}", stderr)
        self.assertIn("Phase 2 Delivery", rendered)
        self.assertIn("INV-2026-042", rendered)
        self.assertEqual(cfg["logo"], local_logo)
        self.assertEqual(cfg["title"], "Phase 2 Milestone Billing")
        self.assertEqual(cfg["doc_type"], "CUSTOM BILLING DRAFT")
        self.assertEqual(cfg["subtitle"], "Prepared for <b>Northwind Labs</b>")
        self.assertEqual(
            cfg["meta"],
            [("INVOICE", "INV-2026-042"), ("CONTRACT", "SOW-900"), ("TERMS", "Net 30")],
        )
        self.assertEqual(cfg["doc_id"], "INV-2026-042")
        self.assertEqual(cfg["watermark"], "")
        self.assertEqual(cfg["footer"], "Custom draft footer")
        self.assertFalse(cfg["cover"])

    def test_markdown_out_and_montage_paths(self) -> None:
        nested_md = self.temp_dir / "nested" / "drafts" / "pro-forma.md"
        out_pdf = self.temp_dir / "pdfs" / "pro-forma.pdf"
        out_png = self.temp_dir / "previews" / "pro-forma.png"

        code, _, _ = self._run_main([
            "--template", "pro-forma-invoice",
            "--var", "client_name=Fabrikam",
            "--var", "amount_due=$4,500.00",
            "--out", str(out_pdf),
            "--markdown-out", str(nested_md),
            "--png", str(out_png),
        ])

        self.assertEqual(code, 0)
        self.assertEqual(len(self.build_calls), 1)
        rendered, _, passed_pdf = self.build_calls[0]
        self.assertEqual(passed_pdf, out_pdf)
        self.assertTrue(nested_md.is_file())
        self.assertEqual(nested_md.read_text(encoding="utf-8"), rendered)
        self.assertEqual(self.montage_calls, [(out_pdf, out_png)])

    def test_missing_bundled_logo_passes_none(self) -> None:
        self.bundled_logo.unlink()

        code, _, _ = self._run_main(["--template", "pro-forma-invoice"])

        self.assertEqual(code, 0)
        self.assertEqual(len(self.build_calls), 1)
        self.assertIsNone(self.build_calls[0][1]["logo"])

    def test_no_pdf_skips_renderer_and_montage(self) -> None:
        code, stdout, _ = self._run_main([
            "--template", "pro-forma-invoice",
            "--var", "client_name=Contoso",
            "--no-pdf",
        ])

        self.assertEqual(code, 0)
        self.assertIn("Contoso", stdout)
        self.assertEqual(self.build_calls, [])
        self.assertEqual(self.montage_calls, [])
        self.assertFalse((self.root / "output").exists())


if __name__ == "__main__":
    unittest.main()
