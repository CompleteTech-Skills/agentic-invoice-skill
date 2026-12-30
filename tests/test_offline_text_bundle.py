"""Integration tests for running the staged text-only bundle completely offline."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATE_QUALITY_PATH = REPO_ROOT / "scripts" / "validate_quality.py"


def _load_validate_quality():
    spec = importlib.util.spec_from_file_location("validate_quality_mod", VALIDATE_QUALITY_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _png_fixture() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _stage_fixture(fixture_root: Path) -> None:
    """Populate a controlled skill tree with runtime scripts, references, metadata, and a PNG."""
    runtime_files = [
        "scripts/render_invoice.py",
        "scripts/render_pdf.py",
        "SKILL.md",
        "skill-package.json",
        "CLAW_HUB_PUBLISHING.md",
        "QUALITY.md",
        "requirements.txt",
        "pyproject.toml",
        ".clawhubignore",
        "agents/openai.yaml",
    ]
    for rel in runtime_files:
        src = REPO_ROOT / rel
        dst = fixture_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    references_src = REPO_ROOT / "references"
    for src in sorted(references_src.rglob("*")):
        if src.is_file():
            dst = fixture_root / src.relative_to(REPO_ROOT)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    logo = fixture_root / "assets" / "logo.png"
    logo.parent.mkdir(parents=True, exist_ok=True)
    logo.write_bytes(_png_fixture())


_PROBE_DRIVER = r"""
import json
import os
import runpy
import socket
import sys
import urllib.request
from pathlib import Path

config = json.loads(sys.argv[1])
report_path = Path(config["report_path"])
checkout_root = Path(config["checkout_root"]).resolve()
mode = config["mode"]

network_attempts = []
checkout_accesses = []


def _flush():
    report_path.write_text(
        json.dumps(
            {
                "network_attempts": network_attempts,
                "checkout_accesses": checkout_accesses,
            }
        ),
        encoding="utf-8",
    )


def _record_and_block(api, *args):
    network_attempts.append({"api": api, "args": repr(args)})
    _flush()
    raise OSError(f"Network access blocked in offline test: {api}")


def _make_blocker(api):
    def blocked(*args, **kwargs):
        _record_and_block(api, *args)

    return blocked


socket.getaddrinfo = _make_blocker("socket.getaddrinfo")
socket.gethostbyname = _make_blocker("socket.gethostbyname")
socket.gethostbyname_ex = _make_blocker("socket.gethostbyname_ex")
socket.getnameinfo = _make_blocker("socket.getnameinfo")
socket.create_connection = _make_blocker("socket.create_connection")
socket.socket.connect = _make_blocker("socket.socket.connect")
socket.socket.connect_ex = _make_blocker("socket.socket.connect_ex")
socket.socket.sendto = _make_blocker("socket.socket.sendto")
urllib.request.urlopen = _make_blocker("urllib.request.urlopen")

_NETWORK_AUDIT_EVENTS = {
    "socket.getaddrinfo",
    "socket.gethostbyname",
    "socket.gethostbyaddr",
    "socket.getnameinfo",
    "socket.connect",
    "socket.sendto",
    "urllib.Request",
}


def _audit_hook(event, args):
    if event in _NETWORK_AUDIT_EVENTS:
        _record_and_block(f"audit:{event}", *args)
    if event == "open" and args:
        raw_path = args[0]
        if isinstance(raw_path, (str, bytes, os.PathLike)):
            try:
                text = os.fsdecode(raw_path)
                if text and "\x00" not in text:
                    resolved = Path(text).resolve()
                    if resolved.is_relative_to(checkout_root):
                        checkout_accesses.append(str(resolved))
                        _flush()
                        raise PermissionError(f"Checkout access blocked: {resolved}")
            except (OSError, ValueError):
                pass


sys.addaudithook(_audit_hook)

exit_code = 0
render_pdf_file = None
try:
    if mode == "probe_fallback":
        try:
            socket.getaddrinfo("example.invalid", 443)
        except OSError:
            pass
    elif mode == "run_entrypoint":
        entry = config["entry"]
        sys.argv = [entry, *config["entry_args"]]
        try:
            runpy.run_path(entry, run_name="__main__")
        except SystemExit as exc:
            if isinstance(exc.code, int):
                exit_code = exc.code
            elif exc.code is None:
                exit_code = 0
            else:
                exit_code = 1
        render_pdf_mod = sys.modules.get("render_pdf")
        if render_pdf_mod is not None and getattr(render_pdf_mod, "__file__", None):
            render_pdf_file = str(Path(render_pdf_mod.__file__).resolve())
finally:
    loaded_from_checkout = []
    for mod_name, mod in list(sys.modules.items()):
        mod_file = getattr(mod, "__file__", None)
        if not mod_file:
            continue
        try:
            resolved = Path(mod_file).resolve()
        except (OSError, ValueError):
            continue
        if resolved.is_relative_to(checkout_root):
            loaded_from_checkout.append({"module": mod_name, "file": str(resolved)})
    report_path.write_text(
        json.dumps(
            {
                "exit_code": exit_code,
                "network_attempts": network_attempts,
                "checkout_accesses": checkout_accesses,
                "loaded_from_checkout": loaded_from_checkout,
                "render_pdf_file": render_pdf_file,
            }
        ),
        encoding="utf-8",
    )

raise SystemExit(exit_code)
"""


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


class OfflineTextBundleTests(unittest.TestCase):
    def test_network_guard_records_caught_attempts(self) -> None:
        with tempfile.TemporaryDirectory(prefix="offline-guard-") as tmp:
            tmp_path = Path(tmp)
            report_path = tmp_path / "report.json"
            work_dir = tmp_path / "cwd"
            work_dir.mkdir()
            config = {
                "mode": "probe_fallback",
                "report_path": str(report_path),
                "checkout_root": str(REPO_ROOT),
            }
            proc = subprocess.run(
                [sys.executable, "-c", _PROBE_DRIVER, json.dumps(config)],
                cwd=work_dir,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(report["network_attempts"]), 1)
            self.assertEqual(report["network_attempts"][0]["api"], "socket.getaddrinfo")

    def test_staged_text_bundle_renders_pdf_offline(self) -> None:
        vq = _load_validate_quality()
        patterns = vq.ignore_patterns()

        with tempfile.TemporaryDirectory(prefix="offline-text-bundle-") as tmp:
            tmp_path = Path(tmp)
            fixture_root = tmp_path / "fixture"
            bundle_root = tmp_path / "bundle"
            work_dir = tmp_path / "unrelated-cwd"
            out_pdf = tmp_path / "out" / "milestone-invoice.pdf"
            out_md = tmp_path / "out" / "milestone-invoice.md"
            report_path = tmp_path / "report.json"
            work_dir.mkdir()

            _stage_fixture(fixture_root)
            self.assertTrue((fixture_root / "assets" / "logo.png").is_file())

            with mock.patch.object(vq, "ROOT", fixture_root):
                candidates = vq.publish_candidate_files(patterns)

            candidate_rels = {path.relative_to(fixture_root).as_posix() for path in candidates}
            self.assertNotIn("assets/logo.png", candidate_rels)
            self.assertIn("scripts/render_invoice.py", candidate_rels)
            self.assertIn("scripts/render_pdf.py", candidate_rels)
            self.assertIn("references/invoice-catalog.md", candidate_rels)
            self.assertIn("references/template-index.json", candidate_rels)
            for path in candidates:
                self.assertNotIn(path.suffix.lower(), vq.BINARY_SUFFIXES)

            for src in candidates:
                rel = src.relative_to(fixture_root)
                dst = bundle_root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

            self.assertFalse((bundle_root / "assets" / "logo.png").exists())

            staged_entry = bundle_root / "scripts" / "render_invoice.py"
            entry_args = [
                "--template",
                "milestone-invoice",
                "--var",
                "invoice_number=INV-2026-0001",
                "--var",
                "milestone_name=Synthetic Milestone One",
                "--var",
                "sow_id=SOW-2026-001",
                "--var",
                "issue_date=2026-12-01",
                "--var",
                "due_date=2026-12-31",
                "--var",
                "line_items=- Milestone 1 delivery: $1,000.00",
                "--var",
                "subtotal=$1,000.00",
                "--var",
                "credit=$0.00",
                "--var",
                "amount_due=$1,000.00",
                "--out",
                str(out_pdf),
                "--markdown-out",
                str(out_md),
            ]
            config = {
                "mode": "run_entrypoint",
                "entry": str(staged_entry),
                "entry_args": entry_args,
                "report_path": str(report_path),
                "checkout_root": str(REPO_ROOT),
            }
            proc = subprocess.run(
                [sys.executable, "-c", _PROBE_DRIVER, json.dumps(config)],
                cwd=work_dir,
                env=_clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")

            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["exit_code"], 0)
            self.assertEqual(report["network_attempts"], [])
            self.assertEqual(report["checkout_accesses"], [])
            self.assertEqual(report["loaded_from_checkout"], [])
            self.assertEqual(
                Path(report["render_pdf_file"]).resolve(),
                (bundle_root / "scripts" / "render_pdf.py").resolve(),
            )

            self.assertTrue(out_pdf.is_file())
            self.assertGreater(out_pdf.stat().st_size, 0)
            self.assertTrue(out_pdf.read_bytes().startswith(b"%PDF-"))

            self.assertTrue(out_md.is_file())
            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("INV-2026-0001", md_text)
            self.assertIn("Synthetic Milestone One", md_text)
            self.assertIn("Milestone 1 delivery", md_text)


if __name__ == "__main__":
    unittest.main()
