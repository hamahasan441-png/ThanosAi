"""Operator commands: ``python -m app.security.cli <command>``.

* ``bootstrap-owner --username NAME``: create the first owner. Refused once
  any user exists. The password is read from the terminal (not echoed) or,
  for automation, from standard input with ``--password-stdin``. It is never
  taken from an argument or an environment variable, which would leak it to
  the process list or shell history.
* ``generate-key [--id ID]``: print a new ``<id>:<base64>`` AES-256 key for
  THANOS_SECRET_KEYS. Put the new key first to rotate; keep old keys after it
  until ``POST /api/v1/security/keys/rewrap`` has run.
* ``verify-audit``: walk the audit chain; exit 1 if it is broken.
* ``backup``: create, verify and restore-test an encrypted backup.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import secrets
import sys

from app.config.settings import get_settings
from app.security.identity import IdentityError
from app.security.runtime import build_security


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.security.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap-owner")
    b.add_argument("--username", required=True)
    b.add_argument("--password-stdin", action="store_true")
    g = sub.add_parser("generate-key")
    g.add_argument("--id", default=None)
    sub.add_parser("verify-audit")
    sub.add_parser("backup")
    args = ap.parse_args(argv)

    if args.cmd == "generate-key":
        kid = args.id or f"k{secrets.token_hex(3)}"
        print(f"{kid}:{base64.b64encode(secrets.token_bytes(32)).decode()}")
        return 0

    rt = build_security(get_settings())
    if rt.store is None or rt.identity is None:
        print(f"security store not configured: {rt.error}", file=sys.stderr)
        return 2
    if args.cmd == "bootstrap-owner":
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\n")
        else:
            password = getpass.getpass("owner password: ")
            if getpass.getpass("repeat: ") != password:
                print("passwords differ", file=sys.stderr)
                return 1
        try:
            user = rt.identity.bootstrap_owner(args.username, password)
        except IdentityError as exc:
            print(f"refused: {exc.message}", file=sys.stderr)
            return 1
        rt.audit(
            actor="cli",
            actor_type="operator",
            action="identity.bootstrap_owner",
            resource=f"user:{user['id']}",
            decision="allow",
        )
        print(json.dumps({"created": user["username"], "role": user["role"], "id": user["id"]}))
        return 0
    if args.cmd == "verify-audit":
        res = rt.store.verify_audit()
        print(json.dumps({k: res[k] for k in ("intact", "records", "head", "problems")}))
        return 0 if res["intact"] else 1
    if args.cmd == "backup":
        assert rt.backups is not None
        if not rt.backups.configured:
            print("backups need THANOS_SECRET_KEYS and THANOS_BACKUP_PATH", file=sys.stderr)
            return 2
        made = rt.backups.create("cli")
        tested = rt.backups.restore_test(made["id"]) if made["status"] == "verified" else None
        print(json.dumps({"backup": made, "restore_test": tested}))
        return 0 if tested and tested["status"] == "restore_tested" else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
