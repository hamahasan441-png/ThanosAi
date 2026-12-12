"""Pillar 1 (CP-044): the owner's encrypted copy of the phone's data directory."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import struct
import tarfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import phone_data as pd
from app.embedded import Bridge, EmbeddedServer, build_settings
from app.phone_data import PhoneDataError, export_data, import_data

PASS = "a long enough passphrase"


def _home(root: Path) -> tuple[Path, sqlite3.Connection]:
    home = root / "thanos"
    (home / "research" / "raw").mkdir(parents=True)
    (home / "secret_keys").write_text("k1:" + "A" * 44)
    # 2.5 MiB of incompressible bytes: the archive crosses several chunks.
    (home / "research" / "raw" / "ticks.bin").write_bytes(os.urandom(5 * pd.CHUNK // 2))
    (home / "state").mkdir()
    (home / "state" / "models.json").write_text('{"openai": ["gpt"]}')
    db = sqlite3.connect(home / "thanos.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    db.executemany("INSERT INTO t (v) VALUES (?)", [(f"row{i}",) for i in range(500)])
    db.commit()  # still in the -wal file while this connection stays open
    return home, db


def _tree(home: Path) -> dict[str, bytes]:
    return {p.relative_to(home).as_posix(): p.read_bytes() for p in sorted(home.rglob("*"))
            if p.is_file() and not p.name.endswith(pd.SKIP_SUFFIXES) and p.suffix != ".db"}


def _rows(db_path: Path) -> list[tuple]:
    con = sqlite3.connect(db_path)
    try:
        return con.execute("SELECT id, v FROM t ORDER BY id").fetchall()
    finally:
        con.close()


def test_round_trip_to_a_new_phone_keeps_every_file_and_the_live_database(tmp_path: Path) -> None:
    home, db = _home(tmp_path / "old")
    try:
        assert (home / "thanos.db-wal").exists()  # the export must not miss WAL contents
        out = export_data(home, tmp_path / "thanos.export", PASS, app_version="0.14.0")
    finally:
        db.close()
    assert out["ok"] and out["files"] == 4
    raw = (tmp_path / "thanos.export").read_bytes()
    assert raw.startswith(pd.MAGIC)
    assert b"row1" not in raw and b"secret_keys" not in raw  # names and data are encrypted

    new_home = tmp_path / "new" / "thanos"
    got = import_data(new_home, tmp_path / "thanos.export", PASS)
    assert got["ok"] and got["files"] == 4 and got["previous_kept_at"] is None
    assert _tree(new_home) == _tree(home)
    assert len(_rows(new_home / "thanos.db")) == 500
    assert _rows(new_home / "thanos.db") == _rows(home / "thanos.db")
    assert not (tmp_path / "new" / "thanos.importing").exists()


def test_import_keeps_the_replaced_data_and_never_deletes_it(tmp_path: Path) -> None:
    home, db = _home(tmp_path)
    db.close()
    export_data(home, tmp_path / "a.export", PASS)
    (home / "state" / "models.json").write_text("changed after the export")
    got = import_data(home, tmp_path / "a.export", PASS)
    kept = Path(got["previous_kept_at"])
    assert kept == tmp_path / "thanos.before-import"
    assert (kept / "state" / "models.json").read_text() == "changed after the export"
    assert (home / "state" / "models.json").read_text() == '{"openai": ["gpt"]}'


def _untouched(home: Path, before: dict[str, bytes]) -> None:
    assert _tree(home) == before
    assert not home.with_name(home.name + ".importing").exists()
    assert not home.with_name(home.name + ".before-import").exists()


def test_wrong_passphrase_is_refused_and_changes_nothing(tmp_path: Path) -> None:
    home, db = _home(tmp_path)
    db.close()
    export_data(home, tmp_path / "a.export", PASS)
    before = _tree(home)
    with pytest.raises(PhoneDataError) as err:
        import_data(home, tmp_path / "a.export", "not the right passphrase")
    assert err.value.code == "wrong_passphrase"
    _untouched(home, before)


def test_a_short_passphrase_is_refused(tmp_path: Path) -> None:
    home, db = _home(tmp_path)
    db.close()
    with pytest.raises(PhoneDataError) as err:
        export_data(home, tmp_path / "a.export", "short")
    assert err.value.code == "weak_passphrase"
    assert not (tmp_path / "a.export").exists()


def _chunks(raw: bytes) -> tuple[bytes, list[bytes]]:
    (n,) = struct.unpack(">I", raw[8:12])
    head, pos, chunks = raw[: 12 + n], 12 + n, []
    while pos < len(raw):
        (m,) = struct.unpack(">I", raw[pos : pos + 4])
        chunks.append(raw[pos : pos + 4 + m])
        pos += 4 + m
    return head, chunks


@pytest.mark.parametrize("damage", ["flip", "truncate", "reorder", "append"])
def test_a_damaged_archive_is_refused_and_changes_nothing(tmp_path: Path, damage: str) -> None:
    home, db = _home(tmp_path)
    db.close()
    export_data(home, tmp_path / "a.export", PASS)
    head, chunks = _chunks((tmp_path / "a.export").read_bytes())
    assert len(chunks) >= 3
    if damage == "flip":
        mid = bytearray(chunks[1])
        mid[100] ^= 0x01
        chunks[1] = bytes(mid)
    elif damage == "truncate":
        chunks = chunks[:-1]
    elif damage == "reorder":
        chunks[0], chunks[1] = chunks[1], chunks[0]
    else:
        chunks.append(chunks[-1])
    (tmp_path / "bad.export").write_bytes(head + b"".join(chunks))
    before = _tree(home)
    with pytest.raises(PhoneDataError) as err:
        import_data(home, tmp_path / "bad.export", PASS)
    assert err.value.code in {"corrupt", "truncated", "wrong_passphrase"}
    _untouched(home, before)


def _forged(path: Path, members: list[tuple[str, bytes]], manifest_files: list[dict]) -> None:
    """An archive built with the real format and key, but chosen contents."""
    salt, prefix = os.urandom(16), os.urandom(7)
    header = json.dumps({"format": pd.FORMAT, "kdf": {"name": "scrypt", **pd.SCRYPT},
                         "salt": salt.hex(), "nonce_prefix": prefix.hex(),
                         "chunk": pd.CHUNK}, sort_keys=True).encode()
    aead = AESGCM(pd._key(PASS, salt, pd.SCRYPT))
    with path.open("wb") as out:
        out.write(pd.MAGIC + struct.pack(">I", len(header)) + header)
        w = pd._EncryptingWriter(out, aead, prefix, pd.MAGIC + header)
        with tarfile.open(fileobj=w, mode="w|") as tar:
            body = json.dumps({"format": pd.FORMAT, "files": manifest_files}).encode()
            info = tarfile.TarInfo(pd.MANIFEST)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
            for name, data in members:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        w.close()


@pytest.mark.parametrize("name", ["data/../escaped", "/etc/passwd", "elsewhere/x", "data/../../x"])
def test_paths_outside_the_data_directory_are_refused(tmp_path: Path, name: str) -> None:
    home, db = _home(tmp_path)
    db.close()
    before = _tree(home)
    _forged(tmp_path / "evil.export", [(name, b"x")],
            [{"path": "escaped", "size": 1, "sha256": "0" * 64}])
    with pytest.raises(PhoneDataError) as err:
        import_data(home, tmp_path / "evil.export", PASS)
    assert err.value.code == "unsafe_file"
    _untouched(home, before)
    assert not (tmp_path / "escaped").exists()


def test_a_file_that_does_not_match_the_manifest_is_refused(tmp_path: Path) -> None:
    home, db = _home(tmp_path)
    db.close()
    before = _tree(home)
    _forged(tmp_path / "f.export", [("data/a.txt", b"hello")],
            [{"path": "a.txt", "size": 5, "sha256": "0" * 64}])
    with pytest.raises(PhoneDataError, match="checksum"):
        import_data(home, tmp_path / "f.export", PASS)
    _untouched(home, before)


def test_a_symbolic_link_in_the_data_directory_is_refused(tmp_path: Path) -> None:
    home, db = _home(tmp_path)
    db.close()
    (home / "link").symlink_to(tmp_path)
    with pytest.raises(PhoneDataError) as err:
        export_data(home, tmp_path / "a.export", PASS)
    assert err.value.code == "unsafe_file"


def test_bridge_refuses_while_the_backend_runs_and_never_echoes_the_passphrase(
    tmp_path: Path,
) -> None:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    home = tmp_path / "thanos"
    bridge = Bridge()
    st = json.loads(bridge.start(str(home), port))
    try:
        assert st["state"] == "running", st
        res = json.loads(bridge.status())["resources"]
        assert res["data_bytes"] > 0 and res["cpu_seconds"] >= 0
        out = json.loads(bridge.export_data(str(home), str(tmp_path / "x.export"), PASS))
        assert out == {"ok": False, "code": "backend_running", "message": out["message"]}
        assert not (tmp_path / "x.export").exists()
    finally:
        bridge.stop()
    out = json.loads(bridge.export_data(str(home), str(tmp_path / "x.export"), PASS))
    assert out["ok"] and out["files"] >= 2  # thanos.db and secret_keys at least
    bad = bridge.import_data(str(home), str(tmp_path / "x.export"), "wrong passphrase!!")
    assert json.loads(bad)["code"] == "wrong_passphrase"
    assert "wrong passphrase!!" not in bad and PASS not in bad
    good = json.loads(bridge.import_data(str(home), str(tmp_path / "x.export"), PASS))
    assert good["ok"], good
    # The restored data starts and keeps its key ring.
    srv = EmbeddedServer(build_settings(home), port)
    try:
        assert srv.start()["state"] == "running"
    finally:
        srv.stop()
