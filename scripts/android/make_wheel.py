"""Package a cross-compiled pydantic-core as a Chaquopy wheel.

Chaquopy's own wheels name extension modules plainly (``_x.so``) and use the
tag ``cp313-cp313-android_24_arm64_v8a`` with build number 0; this follows
that layout. Usage: make_wheel.py SOURCE_DIR LIBRARY OUT_DIR [TAG]
"""

from __future__ import annotations

import base64
import hashlib
import sys
import zipfile
from pathlib import Path

NAME, TAG = "pydantic_core", "cp313-cp313-android_24_arm64_v8a"


def main(src: Path, lib: Path, out: Path, tag: str = TAG) -> Path:
    meta = (src / "PKG-INFO").read_text(encoding="utf-8")
    version = next(line.split(":", 1)[1].strip() for line in meta.splitlines()
                   if line.startswith("Version:"))
    pkg = src / "python" / NAME
    files: dict[str, bytes] = {}
    for p in sorted(pkg.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            files[f"{NAME}/{p.relative_to(pkg).as_posix()}"] = p.read_bytes()
    files[f"{NAME}/_pydantic_core.so"] = lib.read_bytes()
    info = f"{NAME}-{version}.dist-info"
    files[f"{info}/METADATA"] = meta.encode()
    files[f"{info}/LICENSE"] = (src / "LICENSE").read_bytes()
    files[f"{info}/WHEEL"] = (
        f"Wheel-Version: 1.0\nGenerator: thanos-make-wheel\nRoot-Is-Purelib: false\n"
        f"Build: 0\nTag: {tag}\n"
    ).encode()
    record = []
    for name, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record.append(f"{name},sha256={digest},{len(data)}")
    record.append(f"{info}/RECORD,,")
    files[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode()
    wheel = out / f"{NAME}-{version}-0-{tag}.whl"
    with zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    print(wheel)
    return wheel


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:5])
