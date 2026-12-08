import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_secret_scan_accepts_repository() -> None:
    result = _run("check_secrets.py")
    assert result.returncode == 0, result.stdout + result.stderr


def test_secret_scan_rejects_planted_key(tmp_path: Path) -> None:
    sample = tmp_path / "notes.txt"
    sample.write_text("key = " + "AKIA" + ("A" * 16), encoding="utf-8")
    result = _run("check_secrets.py", str(tmp_path))
    assert result.returncode == 1
    assert "aws_access_key" in result.stdout


def test_module_registry() -> None:
    result = _run("check_module_registry.py")
    assert result.returncode == 0, result.stdout + result.stderr


def test_android_structure() -> None:
    result = _run("check_android_structure.py")
    assert result.returncode == 0, result.stdout + result.stderr
