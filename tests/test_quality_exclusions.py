"""Tests for protective filename exclusions in scripts/validate_quality.py."""

from __future__ import annotations

import configparser
import importlib.util
import json
import re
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

MINIMAL_SKILL_MD = """---
name: demo-skill
description: Synthetic skill for exclusion tests.
version: 1.0.0
metadata:
  openclaw:
    skillKey: demo-skill
    homepage: https://github.com/CompleteTech-Skills/agentic-invoice-skill
    requires:
      bins:
        - python3
---
# Demo
"""


def write_text(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


class QualityExclusionsTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "checkout"
        self.root.mkdir()
        self.patcher = mock.patch.object(quality, "ROOT", self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def _seed_minimal_bundle(self, patterns: list[str] | None = None) -> None:
        write_text(self.root, "SKILL.md", MINIMAL_SKILL_MD)
        write_text(self.root, "CLAW_HUB_PUBLISHING.md", "# Publishing\n")
        if patterns is not None:
            write_text(self.root, ".clawhubignore", "\n".join(patterns) + "\n")

    def test_parse_structured_files_skips_protected_names_including_nested(self) -> None:
        protected_malformed = {
            ".env.json": "{not valid json",
            "nested/.env.json": "{not valid json",
            "secrets.json": "{not valid json",
            "nested/deep/secrets.json": "{not valid json",
            ".env.yaml": "key: [unterminated",
            "nested/.env.yaml": "key: [unterminated",
            ".env.ini": "[broken",
            "nested/.env.ini": "[broken",
            "app_secret.ini": "[broken",
            "nested/app_secret.ini": "[broken",
            "app_local.ini": "[broken",
            "nested/app_local.ini": "[broken",
        }
        for rel, body in protected_malformed.items():
            write_text(self.root, rel, body)
        write_text(self.root, "valid.json", json.dumps({"ok": True}))
        write_text(self.root, "nested/valid.yaml", "ok: true\n")
        write_text(self.root, "nested/valid.ini", "[section]\nkey = value\n")

        quality.parse_structured_files()

    def test_parse_structured_files_fails_on_ordinary_malformed_files(self) -> None:
        cases = [
            ("config.json", "{invalid", json.JSONDecodeError),
            ("nested/config.json", "{invalid", json.JSONDecodeError),
            ("config.yaml", "a: [unterminated", yaml.YAMLError),
            ("nested/config.yml", "a: [unterminated", yaml.YAMLError),
            ("config.ini", "[broken", configparser.Error),
            ("nested/config.ini", "[broken", configparser.Error),
        ]
        for rel, body, exc_type in cases:
            with self.subTest(path=rel):
                target = write_text(self.root, rel, body)
                with self.assertRaises(exc_type):
                    quality.parse_structured_files()
                target.unlink()

    def test_parse_structured_files_independent_of_bundle_exclusions(self) -> None:
        write_text(self.root, ".clawhubignore", "ordinary.json\nnested/ignored.ini\n")
        write_text(self.root, "ordinary.json", "{invalid")
        with self.assertRaises(json.JSONDecodeError):
            quality.parse_structured_files()
        (self.root / "ordinary.json").unlink()

        write_text(self.root, "nested/ignored.ini", "[broken")
        with self.assertRaises(configparser.Error):
            quality.parse_structured_files()

    def test_bundle_selection_excludes_protected_names_including_nested(self) -> None:
        write_text(self.root, ".clawhubignore", (REPO_ROOT / ".clawhubignore").read_text(encoding="utf-8"))
        protected = [
            ".env",
            ".env.local",
            ".env.json",
            "nested/.env",
            "nested/.env.yaml",
            "secrets.json",
            "nested/secrets.json",
            "app_secret.ini",
            "nested/app_secret.ini",
            "app_local.ini",
            "nested/app_local.ini",
        ]
        for rel in protected:
            write_text(self.root, rel, "synthetic\n")
        write_text(self.root, "notes.md", "# Notes\n")

        patterns = quality.ignore_patterns()
        candidates = {p.relative_to(self.root).as_posix() for p in quality.publish_candidate_files(patterns)}
        for rel in protected:
            self.assertNotIn(rel, candidates)
        self.assertIn("notes.md", candidates)

    def test_missing_protections_are_reported(self) -> None:
        base_patterns = list(quality.DEFAULT_CLAWHUBIGNORE_PATTERNS)
        self._seed_minimal_bundle(base_patterns)
        quality.validate_clawhub_bundle()

        for required in quality.PROTECTED_CONFIG_PATTERNS:
            with self.subTest(missing=required):
                reduced = [p for p in base_patterns if p != required]
                write_text(self.root, ".clawhubignore", "\n".join(reduced) + "\n")
                with self.assertRaisesRegex(
                    RuntimeError,
                    rf"\.clawhubignore missing required pattern: {re.escape(required)}",
                ):
                    quality.validate_clawhub_bundle()

    def test_installed_fallback_preserves_protections(self) -> None:
        self._seed_minimal_bundle(patterns=None)
        patterns = quality.ignore_patterns()
        for required in quality.PROTECTED_CONFIG_PATTERNS:
            self.assertIn(required, patterns)
        quality.validate_clawhub_bundle()

        (self.root / ".git").mkdir()
        with self.assertRaisesRegex(RuntimeError, r"\.clawhubignore is required"):
            quality.ignore_patterns()

    def test_repo_logo_and_previews_excluded_while_renderers_eligible(self) -> None:
        with mock.patch.object(quality, "ROOT", REPO_ROOT):
            patterns = quality.ignore_patterns()
            candidates = {p.relative_to(REPO_ROOT).as_posix() for p in quality.publish_candidate_files(patterns)}

        for excluded in (
            "assets/logo.png",
            "assets/logo-dark.png",
            "assets/icon.png",
            "assets/social-preview.png",
            "assets/examples/example.png",
            "assets/examples/example.pdf",
            "assets/examples/example.docx",
            "scripts/validate_quality.py",
        ):
            self.assertNotIn(excluded, candidates)

        for generated in ("preview/sample.png", "output/invoice.pdf", "output/invoice.json"):
            self.assertTrue(quality.ignored(generated, patterns), f"expected {generated} to be ignored")

        for renderer in ("scripts/render_invoice.py", "scripts/render_pdf.py"):
            self.assertIn(renderer, candidates)


if __name__ == "__main__":
    unittest.main()
