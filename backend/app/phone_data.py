"""Export and import of the phone's whole THANOS data directory (Pillar 1, CP-044).

The embedded app keeps everything under its private ``files/thanos``, which
Android excludes from backup. An update signed with another key, or a schema
change that is not additive, needs an uninstall, and an uninstall deletes that
directory. This module writes it to one encrypted file the owner keeps, and
restores it.

Archive layout (``THANOSX1``):

    magic(8) | header_len(4, BE) | header JSON | chunk*
    chunk = length(4, BE) | AES-256-GCM(ciphertext + tag)

The header names the KDF (stdlib scrypt, N=2^15, r=8, p=1, as for passwords),
its salt and a 7-byte nonce prefix. Chunk ``i`` uses the nonce
``prefix | i (4 bytes) | last (1 byte)`` and the whole header as associated
data, so chunks cannot be reordered, dropped, truncated or moved to another
archive without failing authentication. The plaintext is a tar stream whose
first member is ``manifest.json`` (every file with its size and SHA-256).

Rules:
- SQLite files are copied with the SQLite backup API, so a database with a
  write-ahead log is exported consistently.
- ``secret_keys`` is included: rows encrypted with it are unreadable without
  it, and the archive itself is encrypted with the owner's passphrase.
  Provider keys are NOT in this directory (they are sealed by the Android
  Keystore, whose keys never leave the phone) and must be entered again.
- Import extracts into a staging directory, refuses anything but plain files
  and directories inside it, checks every file against the manifest, and only
  then swaps directories. The data it replaces is kept as
  ``<home>.before-import`` (one copy), never deleted here.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import shutil
import sqlite3
import struct
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"THANOSX1"
FORMAT = "thanos.phone-data.v1"
CHUNK = 1 << 20
MAX_CHUNK = CHUNK + 16
MAX_HEADER = 4096
MIN_PASSPHRASE = 12
SCRYPT = {"n": 2**15, "r": 8, "p": 1}
SQLITE_HEADER = b"SQLite format 3\x00"
SKIP_SUFFIXES = ("-wal", "-shm", "-journal")
MANIFEST = "manifest.json"


class PhoneDataError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _key(passphrase: str, salt: bytes, kdf: dict[str, int]) -> bytes:
    if len(passphrase) < MIN_PASSPHRASE:
        raise PhoneDataError("weak_passphrase",
                             f"the passphrase needs at least {MIN_PASSPHRASE} characters")
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=kdf["n"], r=kdf["r"], p=kdf["p"],
                          maxmem=128 * 1024 * 1024, dklen=32)


def _nonce(prefix: bytes, index: int, last: bool) -> bytes:
    return prefix + struct.pack(">I", index) + (b"\x01" if last else b"\x00")


class _EncryptingWriter(io.RawIOBase):
    """A write-only stream that encrypts in fixed chunks; ``close`` seals the last."""

    def __init__(self, out: BinaryIO, aead: AESGCM, prefix: bytes, aad: bytes) -> None:
        self._out, self._aead, self._prefix, self._aad = out, aead, prefix, aad
        self._buf = bytearray()
        self._index = 0
        self._sealed = False

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        self._buf += data
        while len(self._buf) > CHUNK:  # keep at least one byte for the final chunk
            self._emit(bytes(self._buf[:CHUNK]), last=False)
            del self._buf[:CHUNK]
        return len(data)

    def _emit(self, plain: bytes, last: bool) -> None:
        if self._index >= 2**32 - 1:
            raise PhoneDataError("too_large", "the archive has too many chunks")
        ct = self._aead.encrypt(_nonce(self._prefix, self._index, last), plain, self._aad)
        self._out.write(struct.pack(">I", len(ct)) + ct)
        self._index += 1

    def close(self) -> None:
        if not self._sealed:
            self._emit(bytes(self._buf), last=True)
            self._buf.clear()
            self._sealed = True
        super().close()


class _DecryptingReader(io.RawIOBase):
    """Reads and authenticates chunks; a missing final chunk is an error, not EOF."""

    def __init__(self, src: BinaryIO, aead: AESGCM, prefix: bytes, aad: bytes) -> None:
        self._src, self._aead, self._prefix, self._aad = src, aead, prefix, aad
        self._buf = b""
        self._index = 0
        self._done = False

    def readable(self) -> bool:
        return True

    def _next(self) -> None:
        head = self._src.read(4)
        if len(head) < 4:
            raise PhoneDataError("truncated", "the archive ends before its last chunk")
        (n,) = struct.unpack(">I", head)
        if n < 16 or n > MAX_CHUNK:
            raise PhoneDataError("corrupt", "a chunk has an impossible length")
        ct = self._src.read(n)
        if len(ct) < n:
            raise PhoneDataError("truncated", "the archive ends inside a chunk")
        for last in (False, True):
            try:
                plain = self._aead.decrypt(_nonce(self._prefix, self._index, last), ct, self._aad)
            except InvalidTag:
                continue
            self._index += 1
            self._buf += plain
            if last:
                if self._src.read(1):
                    raise PhoneDataError("corrupt", "data follows the last chunk")
                self._done = True
            return
        if self._index == 0:
            raise PhoneDataError("wrong_passphrase",
                                 "the passphrase is wrong or this is not a THANOS export")
        raise PhoneDataError("corrupt", f"chunk {self._index} failed authentication")

    def readinto(self, b: Any) -> int:
        while not self._buf and not self._done:
            self._next()
        n = min(len(b), len(self._buf))
        b[:n] = self._buf[:n]
        self._buf = self._buf[n:]
        return n


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _is_sqlite(path: Path) -> bool:
    with path.open("rb") as fh:
        return fh.read(16) == SQLITE_HEADER


def _snapshot(src: Path, dst: Path) -> None:
    a = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    try:
        b = sqlite3.connect(dst)
        try:
            a.backup(b)
        finally:
            b.close()
    finally:
        a.close()


def _files(home: Path) -> list[Path]:
    out = []
    for p in sorted(home.rglob("*")):
        if p.is_symlink():
            raise PhoneDataError("unsafe_file", f"refusing a symbolic link: {p.relative_to(home)}")
        if p.is_file() and not p.name.endswith(SKIP_SUFFIXES):
            out.append(p)
    return out


def export_data(home: str | Path, dest: str | Path, passphrase: str,
                app_version: str = "") -> dict[str, Any]:
    """Write ``home`` to ``dest`` as an encrypted archive. Returns the summary."""
    home, dest = Path(home).resolve(), Path(dest)
    if not home.is_dir():
        raise PhoneDataError("no_data", "there is no THANOS data directory to export")
    salt, prefix = secrets.token_bytes(16), secrets.token_bytes(7)
    aead = AESGCM(_key(passphrase, salt, SCRYPT))
    with tempfile.TemporaryDirectory(prefix="thanos-export-") as tmp:
        staged: list[tuple[str, Path]] = []
        for path in _files(home):
            rel = path.relative_to(home).as_posix()
            if _is_sqlite(path):
                copy = Path(tmp) / f"{len(staged)}.db"
                _snapshot(path, copy)
                staged.append((rel, copy))
            else:
                staged.append((rel, path))
        files = [{"path": rel, "size": src.stat().st_size, "sha256": _sha256(src)}
                 for rel, src in staged]
        manifest = {"format": FORMAT, "created_at": int(time.time()),
                    "app_version": app_version, "files": files}
        header = json.dumps({"format": FORMAT, "kdf": {"name": "scrypt", **SCRYPT},
                             "salt": salt.hex(), "nonce_prefix": prefix.hex(),
                             "chunk": CHUNK}, sort_keys=True).encode()
        part = dest.with_name(dest.name + ".part")
        with part.open("wb") as out:
            out.write(MAGIC + struct.pack(">I", len(header)) + header)
            writer = _EncryptingWriter(out, aead, prefix, MAGIC + header)
            with tarfile.open(fileobj=writer, mode="w|", format=tarfile.PAX_FORMAT) as tar:
                body = json.dumps(manifest, sort_keys=True).encode()
                info = tarfile.TarInfo(MANIFEST)
                info.size, info.mtime = len(body), manifest["created_at"]
                tar.addfile(info, io.BytesIO(body))
                for rel, src in staged:
                    info = tarfile.TarInfo(f"data/{rel}")
                    info.size, info.mtime, info.mode = src.stat().st_size, 0, 0o600
                    with src.open("rb") as fh:
                        tar.addfile(info, fh)
            writer.close()
            out.flush()
            os.fsync(out.fileno())
        os.replace(part, dest)
    return {"ok": True, "files": len(files), "bytes": sum(f["size"] for f in files),
            "archive_bytes": dest.stat().st_size, "sha256": _sha256(dest)}


def _open(src: Path, passphrase: str) -> tuple[BinaryIO, _DecryptingReader]:
    fh = src.open("rb")
    try:
        if fh.read(8) != MAGIC:
            raise PhoneDataError("not_an_export", "this file is not a THANOS data export")
        (n,) = struct.unpack(">I", fh.read(4))
        if not 0 < n <= MAX_HEADER:
            raise PhoneDataError("corrupt", "the archive header is invalid")
        header_bytes = fh.read(n)
        header = json.loads(header_bytes)
        kdf = header.get("kdf", {})
        if header.get("format") != FORMAT or kdf.get("name") != "scrypt":
            fmt = header.get("format")
            raise PhoneDataError("unsupported", f"unsupported archive format {fmt}")
        if (kdf.get("n"), kdf.get("r"), kdf.get("p")) != (SCRYPT["n"], SCRYPT["r"], SCRYPT["p"]):
            raise PhoneDataError("unsupported", "unsupported key-derivation parameters")
        key = _key(passphrase, bytes.fromhex(header["salt"]), SCRYPT)
        prefix = bytes.fromhex(header["nonce_prefix"])
        if len(prefix) != 7:
            raise PhoneDataError("corrupt", "the archive header is invalid")
        return fh, _DecryptingReader(fh, AESGCM(key), prefix, MAGIC + header_bytes)
    except (ValueError, KeyError, struct.error) as exc:
        fh.close()
        raise PhoneDataError("corrupt", "the archive header is invalid") from exc
    except Exception:
        fh.close()
        raise


def _safe_target(staging: Path, name: str) -> Path:
    pure = PurePosixPath(name)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts or pure.parts[0] != "data":
        raise PhoneDataError("unsafe_file", f"refusing the archive path {name!r}")
    target = (staging / Path(*pure.parts[1:])).resolve()
    if staging.resolve() not in target.parents:
        raise PhoneDataError("unsafe_file", f"refusing the archive path {name!r}")
    return target


def import_data(home: str | Path, src: str | Path, passphrase: str) -> dict[str, Any]:
    """Replace ``home`` with the archive's verified contents.

    The caller must have stopped the backend. The replaced data is kept as
    ``<home>.before-import``; an earlier such copy is replaced by this one.
    """
    home, src = Path(home).resolve(), Path(src)
    staging = home.with_name(home.name + ".importing")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    fh, reader = _open(src, passphrase)
    try:
        manifest: dict[str, Any] = {}
        expected: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()
        with fh, tarfile.open(fileobj=io.BufferedReader(reader, CHUNK), mode="r|") as tar:
            for index, member in enumerate(tar):
                if index == 0:
                    if member.name != MANIFEST or not member.isfile():
                        raise PhoneDataError("corrupt", "the archive has no manifest")
                    data = tar.extractfile(member)
                    assert data is not None
                    manifest = json.loads(data.read())
                    if manifest.get("format") != FORMAT:
                        raise PhoneDataError("unsupported", "unsupported manifest format")
                    expected = {f["path"]: f for f in manifest["files"]}
                    continue
                if not member.isfile():
                    raise PhoneDataError("unsafe_file",
                                         f"refusing a non-file entry {member.name!r}")
                target = _safe_target(staging, member.name)
                rel = target.relative_to(staging.resolve()).as_posix()
                if rel not in expected or rel in seen:
                    raise PhoneDataError("corrupt", f"{rel} is not in the manifest")
                target.parent.mkdir(parents=True, exist_ok=True)
                body = tar.extractfile(member)
                assert body is not None
                h, size = hashlib.sha256(), 0
                with target.open("wb") as out:
                    for block in iter(lambda: body.read(CHUNK), b""):
                        h.update(block)
                        size += len(block)
                        out.write(block)
                if h.hexdigest() != expected[rel]["sha256"] or size != expected[rel]["size"]:
                    raise PhoneDataError("corrupt", f"{rel} does not match its checksum")
                os.chmod(target, 0o600)
                seen.add(rel)
            if not manifest:
                raise PhoneDataError("corrupt", "the archive has no manifest")
            missing = sorted(set(expected) - seen)
            if missing:
                raise PhoneDataError("corrupt", f"files missing from the archive: {missing[:3]}")
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    previous = home.with_name(home.name + ".before-import")
    kept = None
    if home.exists():
        if previous.exists():
            shutil.rmtree(previous)
        os.replace(home, previous)
        kept = str(previous)
    os.replace(staging, home)
    return {"ok": True, "files": len(seen), "bytes": sum(f["size"] for f in expected.values()),
            "created_at": manifest.get("created_at"),
            "app_version": manifest.get("app_version", ""),
            "previous_kept_at": kept}
