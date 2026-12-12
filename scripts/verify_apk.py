"""Verify an APK before it is kept as an artifact or handed to anyone.

Checks without the Android SDK:
  - the file is a readable ZIP whose every entry passes its CRC;
  - AndroidManifest.xml, resources.arsc and at least one classes*.dex exist;
  - an APK Signing Block (v2/v3) sits before the central directory, or a v1
    signature is present (an unsigned APK cannot be installed);
  - with --embedded: the Python runtime for each --abi and Chaquopy assets.

With --aapt2 PATH (build-tools), also:
  - the package name (--package) and versionName prefix (--version);
  - --release: the app is not debuggable and does not allow cleartext;
  - --debug: the app is debuggable (a debug build that is not is miswired).

Prints the size and SHA-256. Exits 1 naming every failed check.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import struct
import subprocess  # nosec B404 - runs only the aapt2 path the caller gives
import sys
import zipfile
from pathlib import Path

SIG_BLOCK_MAGIC = b"APK Sig Block 42"
EOCD_MAGIC = b"PK\x05\x06"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def has_signing_block(path: Path) -> bool:
    data = path.read_bytes()
    # The EOCD record is in the last 64 KiB + 22 bytes (comment length is 16-bit).
    at = data.rfind(EOCD_MAGIC, max(0, len(data) - 65557))
    if at < 0:
        return False
    (cd_offset,) = struct.unpack_from("<I", data, at + 16)
    if cd_offset < 24 or cd_offset > len(data):
        return False
    return data[cd_offset - 16 : cd_offset] == SIG_BLOCK_MAGIC


def zip_checks(path: Path, embedded: bool, abis: list[str]) -> list[str]:
    problems: list[str] = []
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        return [f"not a ZIP archive: {exc}"]
    with zf:
        bad = zf.testzip()
        if bad is not None:
            problems.append(f"CRC check failed for {bad}")
        names = zf.namelist()
    if "AndroidManifest.xml" not in names:
        problems.append("no AndroidManifest.xml")
    if "resources.arsc" not in names:
        problems.append("no resources.arsc")
    if not any(re.fullmatch(r"classes\d*\.dex", n) for n in names):
        problems.append("no classes*.dex")
    v1 = any(re.fullmatch(r"META-INF/[^/]+\.(RSA|DSA|EC)", n) for n in names)
    if not (has_signing_block(path) or v1):
        problems.append("unsigned: no APK Signing Block and no v1 signature")
    if embedded:
        if not any(n.startswith("assets/chaquopy/") for n in names):
            problems.append("embedded: no assets/chaquopy/ (the Python app and stdlib)")
        for abi in abis:
            runtime = re.compile(rf"lib/{re.escape(abi)}/libpython3\.\d+\.so")
            if not any(runtime.fullmatch(n) for n in names):
                problems.append(f"embedded: no lib/{abi}/libpython3.*.so")
    return problems


def aapt2_checks(aapt2: str, path: Path, package: str | None, version: str | None,
                 release: bool, debug: bool) -> list[str]:
    problems: list[str] = []
    badging = subprocess.run(  # nosec B603 - fixed argv, no shell
        [aapt2, "dump", "badging", str(path)], capture_output=True, text=True, check=False
    )
    if badging.returncode != 0:
        return [f"aapt2 dump badging failed: {badging.stderr.strip()[:300]}"]
    out = badging.stdout
    m = re.search(r"package: name='([^']+)'.*?versionName='([^']*)'", out)
    if m is None:
        return ["aapt2 badging has no package line"]
    name, version_name = m.group(1), m.group(2)
    print(f"package {name} versionName {version_name}")
    if package and name != package:
        problems.append(f"package is {name}, expected {package}")
    if version and not version_name.startswith(version):
        problems.append(f"versionName is {version_name}, expected {version}*")
    debuggable = "application-debuggable" in out
    if release and debuggable:
        problems.append("release APK is debuggable")
    if debug and not debuggable:
        problems.append("debug APK is not debuggable")
    if release:
        tree = subprocess.run(  # nosec B603 - fixed argv, no shell
            [aapt2, "dump", "xmltree", "--file", "AndroidManifest.xml", str(path)],
            capture_output=True, text=True, check=False,
        )
        if tree.returncode != 0:
            problems.append(f"aapt2 dump xmltree failed: {tree.stderr.strip()[:300]}")
        elif re.search(r"usesCleartextTraffic\(0x[0-9a-f]+\)=\(type 0x12\)0xffffffff", tree.stdout):
            problems.append("release APK allows cleartext traffic for every host")
    return problems


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Verify an APK artifact.")
    ap.add_argument("apk", type=Path)
    ap.add_argument("--embedded", action="store_true", help="expect the embedded Python runtime")
    ap.add_argument("--abi", action="append", default=[], help="ABI to require (embedded)")
    ap.add_argument("--aapt2", help="path to build-tools aapt2 for manifest checks")
    ap.add_argument("--package")
    ap.add_argument("--version")
    kind = ap.add_mutually_exclusive_group()
    kind.add_argument("--release", action="store_true")
    kind.add_argument("--debug", action="store_true")
    args = ap.parse_args(argv)
    if not args.apk.is_file():
        print(f"apk check failed: {args.apk} does not exist", file=sys.stderr)
        return 1
    abis = args.abi or (["arm64-v8a"] if args.embedded else [])
    problems = zip_checks(args.apk, args.embedded, abis)
    if args.aapt2:
        problems += aapt2_checks(args.aapt2, args.apk, args.package, args.version,
                                 args.release, args.debug)
    elif args.package or args.version or args.release or args.debug:
        problems.append("--package/--version/--release/--debug need --aapt2")
    print(f"{args.apk.name}: {args.apk.stat().st_size} bytes, sha256 {sha256(args.apk)}")
    for p in problems:
        print(f"apk check failed: {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
