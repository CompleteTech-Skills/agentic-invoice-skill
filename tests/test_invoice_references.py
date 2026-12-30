"""Offline checks for canonical invoice repository references."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("validate_quality", REPO_ROOT / "scripts/validate_quality.py")
assert SPEC and SPEC.loader
quality = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(quality)

CANONICAL_REPOSITORY = "CompleteTech-Skills/agentic-invoice-skill"
CANONICAL_HOMEPAGE = f"https://github.com/{CANONICAL_REPOSITORY}"


class InvoiceReferenceTests(unittest.TestCase):
    def test_package_and_skill_metadata_match_canonical_repository(self) -> None:
        package = json.loads((REPO_ROOT / "skill-package.json").read_text(encoding="utf-8"))
        skill = yaml.safe_load((REPO_ROOT / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[1])
        homepage = skill["metadata"]["openclaw"]["homepage"]

        self.assertEqual(package["repository"], CANONICAL_REPOSITORY)
        self.assertEqual(homepage, CANONICAL_HOMEPAGE)
        self.assertEqual(homepage.removeprefix("https://github.com/"), package["repository"])

    def test_referenced_package_inputs_and_scripts_exist(self) -> None:
        package = json.loads((REPO_ROOT / "skill-package.json").read_text(encoding="utf-8"))
        for rel_path in [*package["entrypoints"], *package["example_inputs"]]:
            with self.subTest(path=rel_path):
                path = (REPO_ROOT / rel_path).resolve()
                self.assertTrue(path.is_relative_to(REPO_ROOT.resolve()))
                self.assertTrue(path.is_file(), f"missing referenced file: {rel_path}")

    def test_skill_distinguishes_renderer_logo_defaults(self) -> None:
        skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")

        self.assertIn(
            "`render_invoice.py` uses `assets/logo.png` by default when the file exists; "
            "`render_pdf.py` draws a logo only when `--logo` is given, so pass "
            "`--logo assets/logo.png` in a full checkout.",
            skill,
        )

    def test_quality_validator_rejects_unrelated_homepage(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        skill = """---
name: demo-skill
description: Synthetic skill.
version: 1.0.0
metadata:
  openclaw:
    skillKey: demo-skill
    homepage: https://github.com/unrelated/demo-skill
    requires:
      bins: [python3]
---
# Demo
"""
        (root / "SKILL.md").write_text(skill, encoding="utf-8")
        (root / ".clawhubignore").write_text("\n".join(quality.DEFAULT_CLAWHUBIGNORE_PATTERNS), encoding="utf-8")
        with mock.patch.object(quality, "ROOT", root):
            with self.assertRaisesRegex(RuntimeError, "homepage"):
                quality.validate_clawhub_bundle()

    def test_no_pdf_writes_markdown_out(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            markdown_out = Path(temporary) / "nested" / "draft.md"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "scripts/render_invoice.py"),
                    "--template",
                    "pilot-deposit-invoice",
                    "--no-pdf",
                    "--markdown-out",
                    str(markdown_out),
                    "--var",
                    "invoice_number=INV-1001",
                ],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertTrue(markdown_out.is_file())
            self.assertEqual(markdown_out.read_text(encoding="utf-8"), proc.stdout.strip())
            self.assertIn("INV-1001", proc.stdout)


if __name__ == "__main__":
    unittest.main()
