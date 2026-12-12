"""Tests for the release guards: the APK verifier and the docs consistency check."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        capture_output=True, text=True, check=False,
    )


def _apk(path: Path, *, signed: bool, extra: dict[str, bytes] | None = None) -> Path:
    entries = {
        "AndroidManifest.xml": b"\x03\x00\x08\x00",
        "resources.arsc": b"\x02\x00\x0c\x00",
        "classes.dex": b"dex\n035\x00",
        **(extra or {}),
    }
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    if not signed:
        return path
    # Insert a minimal APK Signing Block before the central directory and
    # move the EOCD's central-directory offset past it, as apksigner does.
    data = path.read_bytes()
    eocd = data.rfind(b"PK\x05\x06")
    (cd,) = struct.unpack_from("<I", data, eocd + 16)
    pair = struct.pack("<QI", 4, 0x7109871A)  # id/value pair, value empty
    size = len(pair) + 8 + 16
    block = struct.pack("<Q", size) + pair + struct.pack("<Q", size) + b"APK Sig Block 42"
    out = bytearray(data[:cd] + block + data[cd:])
    struct.pack_into("<I", out, eocd + len(block) + 16, cd + len(block))
    path.write_bytes(bytes(out))
    return path


def test_apk_verifier_accepts_a_signed_apk(tmp_path: Path) -> None:
    r = run("verify_apk.py", str(_apk(tmp_path / "a.apk", signed=True)))
    assert r.returncode == 0, r.stderr
    assert "sha256" in r.stdout


def test_apk_verifier_rejects_an_unsigned_apk(tmp_path: Path) -> None:
    r = run("verify_apk.py", str(_apk(tmp_path / "u.apk", signed=False)))
    assert r.returncode == 1
    assert "unsigned" in r.stderr


def test_apk_verifier_rejects_a_corrupt_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.apk"
    bad.write_bytes(b"not a zip")
    r = run("verify_apk.py", str(bad))
    assert r.returncode == 1
    assert "not a ZIP" in r.stderr


def test_apk_verifier_requires_the_embedded_runtime(tmp_path: Path) -> None:
    plain = _apk(tmp_path / "p.apk", signed=True)
    r = run("verify_apk.py", str(plain), "--embedded")
    assert r.returncode == 1
    assert "assets/chaquopy/" in r.stderr and "libpython" in r.stderr
    phone = _apk(tmp_path / "e.apk", signed=True, extra={
        "assets/chaquopy/app.imy": b"x",
        "lib/arm64-v8a/libpython3.13.so": b"x",
    })
    assert run("verify_apk.py", str(phone), "--embedded").returncode == 0


def test_apk_verifier_refuses_manifest_flags_without_aapt2(tmp_path: Path) -> None:
    r = run("verify_apk.py", str(_apk(tmp_path / "a.apk", signed=True)), "--release")
    assert r.returncode == 1
    assert "need --aapt2" in r.stderr


def test_docs_consistency_passes_on_the_repository() -> None:
    r = run("check_docs_consistency.py")
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def docs_copy(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel in ("CHECKPOINTS.md", "NEXT_ACTIONS.md", "PROJECT_MEMORY.md",
                "docs/DEVELOPMENT_STATUS.md", "docs/EXECUTION_JOURNAL.json",
                "docs/MASTER_AUDIT_2026.md", "docs/VERIFICATION_MATRIX.md",
                "docs/RELEASE_READINESS.md", "docs/NEXT_ACTIONS.md",
                "android/app/build.gradle.kts"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, root / rel)
    shutil.copytree(ROOT / "backend/migrations/versions", root / "backend/migrations/versions",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return root


def test_docs_consistency_rejects_a_stale_migration_head(docs_copy: Path) -> None:
    status = docs_copy / "docs/DEVELOPMENT_STATUS.md"
    status.write_text(status.read_text() + "\nMigration head is `0009_security`.\n")
    r = run("check_docs_consistency.py", "--root", str(docs_copy))
    assert r.returncode == 1
    assert "migration head is 0009_security" in r.stderr


def test_docs_consistency_rejects_a_new_unrecorded_checkpoint(docs_copy: Path) -> None:
    cps = docs_copy / "CHECKPOINTS.md"
    cps.write_text(cps.read_text() + "\n## CP-999 — a later checkpoint\n")
    r = run("check_docs_consistency.py", "--root", str(docs_copy))
    assert r.returncode == 1
    assert "CP-999" in r.stderr


def test_docs_consistency_rejects_a_bad_journal_task(docs_copy: Path) -> None:
    path = docs_copy / "docs/EXECUTION_JOURNAL.json"
    journal = json.loads(path.read_text())
    journal["tasks"].append({"id": "x", "title": "t", "status": "finished",
                             "files": [], "verification": ""})
    path.write_text(json.dumps(journal))
    r = run("check_docs_consistency.py", "--root", str(docs_copy))
    assert r.returncode == 1
    assert "status 'finished'" in r.stderr
