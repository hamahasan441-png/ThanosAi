"""Regenerate the tables of docs/PHASE14_API_SECURITY_MATRIX.md from the route policy.

The prose at the top of the document is written by hand; this script rewrites only the
entry counts in "Totals", the "By area" table and the "Every route" table, so the
document cannot drift from the table the server enforces.

    python scripts/generate_security_matrix.py          # rewrite the file
    python scripts/generate_security_matrix.py --check  # exit 1 if it is stale
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.security.rbac import ROLES, SERVICE_FORBIDDEN  # noqa: E402
from app.security.route_policy import MUTATIONS, POLICY  # noqa: E402

DOC = ROOT / "docs" / "PHASE14_API_SECURITY_MATRIX.md"
SHORT = {"observer": "Obs", "researcher": "Res", "operator": "Op", "administrator": "Adm",
         "owner": "Own"}


def allowed(r) -> str:
    if r.auth == "public":
        return "anyone"
    if r.auth == "bridge":
        return "MT5 terminal key (v2)"
    if r.permission == "self":
        return "any signed-in identity"
    roles = " ".join(SHORT[name] for name, perms in ROLES.items() if r.permission in perms)
    return roles if r.permission in SERVICE_FORBIDDEN else f"{roles}, svc"


def area(path: str) -> str:
    if path.startswith(("/api/v1/", "/docs/")):
        return "/docs"
    return "/" + path.strip("/").split("/")[0]


def totals() -> str:
    auth = Counter(r.auth for r in POLICY.values())
    kind = Counter(r.mutation for r in POLICY.values())
    served = sum(1 for _, p in POLICY if p != "/docs/oauth2-redirect")
    by_auth = ", ".join(f"{auth[a]} `{a}`" for a in ("authenticated", "public", "bridge"))
    by_kind = ", ".join(f"{kind[m]} `{m}`" for m in MUTATIONS)
    return (f"- **{len(POLICY)} policy entries:** {served} served routes under `/api/v1` "
            f"plus `/docs/oauth2-redirect`.\n"
            f"  - By auth: {by_auth}.\n"
            f"  - By kind: {by_kind}.\n")


def by_area() -> str:
    rows: dict[str, list[int]] = {}
    for (_, path), r in POLICY.items():
        c = rows.setdefault(area(path), [0, 0, 0])
        c[0] += 1
        c[1] += r.mutation in ("write", "admin")
        c[2] += r.idempotency_required
    head = ("| Area | Routes | Mutations (write/admin) | Admin (Idempotency-Key) |\n"
            "| --- | --- | --- | --- |\n")
    return head + "".join(f"| `{a}` | {n} | {w} | {i} |\n" for a, (n, w, i) in rows.items())


def every_route() -> str:
    head = ("| Method | Path | Auth | Permission | Kind | Rate | Audit | Allowed |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- |\n")
    return head + "".join(
        f"| {m} | `{p}` | {r.auth} | {r.permission or '-'} | {r.mutation} | {r.rate} | "
        f"{'yes' if r.audit else 'denials'} | {allowed(r)} |\n"
        for (m, p), r in POLICY.items())


def render(text: str) -> str:
    text = re.sub(r"- \*\*\d+ policy entries:\*\*.*?\n  - By auth:.*?\n  - By kind:.*?\n",
                  lambda _: totals(), text, count=1, flags=re.S)
    text = re.sub(r"(## By area\n\n)\| Area \|.*?\n(?=\n## )",
                  lambda m: m.group(1) + by_area(), text, count=1, flags=re.S)
    return re.sub(r"(## Every route\n\n)\| Method \|.*\Z",
                  lambda m: m.group(1) + every_route(), text, count=1, flags=re.S)


def main() -> int:
    old = DOC.read_text(encoding="utf-8")
    new = render(old)
    if "--check" in sys.argv:
        if new != old:
            print(f"{DOC.relative_to(ROOT)} is stale: run scripts/generate_security_matrix.py")
            return 1
        print("security matrix ok")
        return 0
    DOC.write_text(new, encoding="utf-8")
    print(f"wrote {DOC.relative_to(ROOT)}: {len(POLICY)} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
