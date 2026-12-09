"""Encrypted logical backups, verification and isolated restore tests.

A backup is one file: gzip-compressed JSON lines (a manifest, then one line
per row) encrypted with AES-256-GCM under the active SecretBox key. It holds
the security tables (users, roles, audit chain, incidents, agent policies,
bridge key ciphertexts), the trading tables (packages, eligibility, risk
profiles, journal, kill switches, accounts), dataset metadata (ids, versions,
hashes; not the bars) and a non-secret configuration snapshot.

Not included: session and service-token hashes, nonces and idempotency
records (short-lived), and any plaintext secret. Values already encrypted in
the database stay encrypted inside the encrypted backup.

Rules:
* a new backup is written to a new file name and renamed only when complete,
  so it can never overwrite an existing backup;
* retention removes only verified backups beyond the newest ``keep`` verified
  ones; the newest verified backup is never removed, and unverified or failed
  backups never count towards ``keep``;
* a restore test loads the backup into a new temporary SQLite database,
  re-verifies the audit chain there, compares row counts, then deletes the
  temporary database. It never touches the live database.
"""

from __future__ import annotations

import gzip
import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import MetaData, select

from app.security.crypto import SecretBox, sha256_hex
from app.security.store import (
    AUDIT_FIELDS,
    GENESIS,
    SecBackup,
    SecurityBase,
    SecurityStore,
    audit_hash,
    canonical,
)

FORMAT = "thanos-backup/1"
EXCLUDED = {"sec_sessions", "sec_service_tokens", "sec_nonces", "sec_idempotency", "sec_backups"}


class BackupError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _rows(engine: Any, metadata: MetaData, exclude: set[str]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    with engine.connect() as c:
        for t in metadata.sorted_tables:
            if t.name in exclude:
                continue
            try:
                rows = c.execute(select(t)).mappings().all()
            except Exception:  # table not created in this deployment
                continue
            out[t.name] = [dict(r) for r in rows]
    return out


class BackupService:
    def __init__(
        self,
        store: SecurityStore,
        box: SecretBox | None,
        path: str | None,
        *,
        keep: int = 7,
        sources: dict[str, tuple[Any, MetaData]] | None = None,
        datasets: Callable[[], list[dict[str, Any]]] | None = None,
        config: Callable[[], dict[str, Any]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.box = box
        self.path = Path(path) if path else None
        self.keep = keep
        self.sources = sources or {}
        self.datasets = datasets
        self.config = config
        self.clock = clock

    @property
    def configured(self) -> bool:
        return self.box is not None and self.path is not None

    def status(self) -> dict[str, Any]:
        if not self.configured:
            missing = [
                n
                for n, v in (("THANOS_SECRET_KEYS", self.box), ("THANOS_BACKUP_PATH", self.path))
                if v is None
            ]
            return {"status": "not_configured", "missing": missing, "backups": []}
        rows = self.list()
        good = [b for b in rows if b["status"] in ("verified", "restore_tested")]
        return {
            "status": "ok" if good else "no_verified_backup",
            "latest_verified_at": good[0]["verified_at"] if good else None,
            "latest_restore_test_at": max((b["restore_tested_at"] or 0 for b in rows), default=None)
            or None,
            "keep": self.keep,
            "backups": rows[:50],
        }

    def _need(self) -> tuple[SecretBox, Path]:
        if self.box is None or self.path is None:
            raise BackupError(
                "not_configured", "backups need THANOS_SECRET_KEYS and THANOS_BACKUP_PATH"
            )
        return self.box, self.path

    # ------------------------------------------------------------ create
    def create(self, actor: str) -> dict[str, Any]:
        box, root = self._need()
        root.mkdir(parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        now = self.clock()
        tables: dict[str, list[dict[str, Any]]] = {}
        tables.update(
            {
                f"security.{k}": v
                for k, v in _rows(self.store.engine, SecurityBase.metadata, EXCLUDED).items()
            }
        )
        for name, (engine, md) in self.sources.items():
            tables.update({f"{name}.{k}": v for k, v in _rows(engine, md, set()).items()})
        manifest: dict[str, Any] = {
            "format": FORMAT,
            "created_at": now,
            "created_by": actor,
            "tables": {
                k: {"rows": len(v), "sha256": sha256_hex(canonical(v))} for k, v in tables.items()
            },
            "datasets": self.datasets() if self.datasets else [],
            "config": self.config() if self.config else {},
            "audit_head": self.store.verify_audit()["head"],
        }
        lines = [canonical({"manifest": manifest})] + [
            canonical({"table": k, "rows": v}) for k, v in tables.items()
        ]
        plain = gzip.compress("\n".join(lines).encode(), mtime=0)
        with self.store.tx() as s:
            rec = SecBackup(
                path="",
                created_at=now,
                created_by=actor,
                sha256="",
                size=0,
                encrypted=True,
                status="writing",
            )
            s.add(rec)
            s.flush()
            bid = rec.id
        blob = box.encrypt(plain, aad=f"{FORMAT}:{bid}".encode()).encode()
        final = root / f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(now))}-{bid}.thb"
        tmp = final.with_suffix(".tmp")
        with open(tmp, "xb") as f:  # "x": never overwrite
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        if final.exists():
            raise BackupError("exists", "refusing to overwrite an existing backup")
        os.rename(tmp, final)
        with self.store.tx() as s:
            r = s.get(SecBackup, bid)
            assert r is not None
            r.path, r.sha256, r.size, r.status = str(final), sha256_hex(blob), len(blob), "written"
            r.detail = canonical(
                {"tables": len(tables), "rows": sum(len(v) for v in tables.values())}
            )
        return self.verify(bid)

    # ------------------------------------------------------------ read and verify
    def _load(self, bid: str) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
        box, _root = self._need()
        with self.store.tx() as s:
            r = s.get(SecBackup, bid)
            if r is None:
                raise BackupError("not_found", "no such backup")
            path, digest = r.path, r.sha256
        blob = Path(path).read_bytes()
        if sha256_hex(blob) != digest:
            raise BackupError("hash_mismatch", "backup file does not match its recorded SHA-256")
        plain = gzip.decompress(box.decrypt(blob.decode(), aad=f"{FORMAT}:{bid}".encode()))
        lines = plain.decode().split("\n")
        manifest = json.loads(lines[0])["manifest"]
        tables = {}
        for line in lines[1:]:
            d = json.loads(line)
            tables[d["table"]] = d["rows"]
        return manifest, tables

    def verify(self, bid: str) -> dict[str, Any]:
        self._need()
        with self.store.tx() as s:
            if s.get(SecBackup, bid) is None:
                raise BackupError("not_found", "no such backup")
        problems: list[str] = []
        try:
            manifest, tables = self._load(bid)
        except BackupError as exc:
            problems.append(exc.code)
            manifest, tables = {}, {}
        except Exception as exc:  # decryption or format failure
            problems.append(f"unreadable: {type(exc).__name__}")
            manifest, tables = {}, {}
        if manifest:
            if manifest.get("format") != FORMAT:
                problems.append("unknown format")
            for name, meta in manifest["tables"].items():
                rows = tables.get(name)
                if rows is None:
                    problems.append(f"{name} missing")
                elif len(rows) != meta["rows"] or sha256_hex(canonical(rows)) != meta["sha256"]:
                    problems.append(f"{name} does not match the manifest")
            chain = verify_chain(tables.get("security.sec_audit", []))
            if not chain["intact"]:
                problems.append("audit chain in the backup does not verify")
        status = "verified" if not problems else "failed"
        now = self.clock()
        with self.store.tx() as s:
            r = s.get(SecBackup, bid)
            if r is not None:
                r.status = status if r.status != "restore_tested" or problems else r.status
                r.verified_at = now if not problems else r.verified_at
                r.detail = canonical(json.loads(r.detail or "{}") | {"problems": problems})
        if not problems:
            self.prune()
        return {"id": bid, "status": status, "problems": problems, "tables": len(tables)}

    def restore_test(self, bid: str) -> dict[str, Any]:
        """Restore into a temporary SQLite database and check it; never the live one."""
        manifest, tables = self._load(bid)
        tmp = tempfile.mkdtemp(prefix="thanos-restore-")
        try:
            url = f"sqlite:///{Path(tmp) / 'restore.db'}"
            restored = SecurityStore(url, create=True)
            mds = {"security": SecurityBase.metadata} | {
                n: md for n, (_e, md) in self.sources.items()
            }
            eng = restored.engine
            for md in mds.values():
                md.create_all(eng)
            counts: dict[str, int] = {}
            with eng.begin() as c:
                for full, rows in tables.items():
                    src, _, name = full.partition(".")
                    t = mds.get(src, MetaData()).tables.get(name)
                    if t is None or not rows:
                        counts[full] = 0 if t is not None else -1
                        continue
                    c.execute(t.insert(), rows)
                    counts[full] = len(rows)
            mismatched = [k for k, v in manifest["tables"].items() if counts.get(k) != v["rows"]]
            chain = restored.verify_audit()
            restored.engine.dispose()
            ok = not mismatched and chain["intact"]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        now = self.clock()
        with self.store.tx() as s:
            r = s.get(SecBackup, bid)
            if r is not None and ok:
                r.status, r.restore_tested_at = "restore_tested", now
        return {
            "id": bid,
            "status": "restore_tested" if ok else "restore_failed",
            "tables_restored": len(counts),
            "rows_restored": sum(v for v in counts.values() if v > 0),
            "count_mismatches": mismatched,
            "audit_chain_intact": chain["intact"],
            "temporary_database_removed": not Path(tmp).exists(),
        }

    # ------------------------------------------------------------ list and prune
    def list(self) -> list[dict[str, Any]]:
        with self.store.tx() as s:
            return [
                {
                    "id": r.id,
                    "file": Path(r.path).name if r.path else "",
                    "created_at": r.created_at,
                    "created_by": r.created_by,
                    "sha256": r.sha256,
                    "size": r.size,
                    "encrypted": r.encrypted,
                    "status": r.status,
                    "verified_at": r.verified_at,
                    "restore_tested_at": r.restore_tested_at,
                    "detail": json.loads(r.detail or "{}"),
                }
                for r in s.scalars(select(SecBackup).order_by(SecBackup.created_at.desc()))
            ]

    def prune(self) -> list[str]:
        good = [b for b in self.list() if b["status"] in ("verified", "restore_tested")]
        removed = []
        for b in good[max(1, self.keep) :]:  # never the newest verified one
            with self.store.tx() as s:
                r = s.get(SecBackup, b["id"])
                if r is None:
                    continue
                try:
                    Path(r.path).unlink(missing_ok=True)
                except OSError:
                    continue
                r.status = "pruned"
            removed.append(b["id"])
        return removed


def verify_chain(rows: list[dict[str, Any]]) -> dict[str, Any]:
    prev, expect = GENESIS, 1
    for d in sorted(rows, key=lambda r: r["seq"]):
        if (
            d["seq"] != expect
            or d["prev_hash"] != prev
            or audit_hash({k: d[k] for k in AUDIT_FIELDS}) != d["hash"]
        ):
            return {"intact": False, "broken_at": d["seq"]}
        prev, expect = d["hash"], d["seq"] + 1
    return {"intact": True, "records": len(rows), "head": prev}
