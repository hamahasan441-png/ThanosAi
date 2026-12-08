"""Dependency inventory and assessment. Nothing here installs or upgrades a package."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

from ai.engineering.errors import EngineeringError
from ai.engineering.paths import iter_files, relative_posix

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    tomllib = None  # type: ignore[assignment]

OSV_URL = "https://api.osv.dev/v1/query"
OSV_ECOSYSTEMS = {"pypi": "PyPI", "npm": "npm", "maven": "Maven", "go": "Go", "cargo": "crates.io"}
_REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*?)\s*(?:;.*)?$")
_EXACT = re.compile(r"^==\s*[\w.+-]+$|^\d[\w.+-]*$")


@dataclass
class Dependency:
    ecosystem: str
    name: str
    spec: str
    source: str
    scope: str = "runtime"

    @property
    def pinned(self) -> bool:
        return bool(_EXACT.match(self.spec.strip()))

    def as_dict(self) -> dict[str, object]:
        body = asdict(self)
        body["pinned"] = self.pinned
        return body


def _python_requirement(raw: str, source: str, scope: str) -> Dependency | None:
    match = _REQ.match(raw)
    if not match or raw.strip().startswith(("#", "-")):
        return None
    return Dependency("pypi", match.group(1).lower(), match.group(3).strip(), source, scope)


def inventory(root: Path) -> dict[str, object]:
    deps: list[Dependency] = []
    notes: list[str] = []
    for path in iter_files(root):
        rel = relative_posix(root, path)
        name = path.name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if name == "pyproject.toml":
            if tomllib is None:
                notes.append(f"{rel}: tomllib unavailable on this Python; not parsed")
                continue
            try:
                data = tomllib.loads(text)
            except tomllib.TOMLDecodeError:
                notes.append(f"{rel}: invalid TOML")
                continue
            project = data.get("project", {})
            for raw in project.get("dependencies", []) or []:
                item = _python_requirement(str(raw), rel, "runtime")
                if item:
                    deps.append(item)
            for group, rows in (project.get("optional-dependencies", {}) or {}).items():
                for raw in rows:
                    item = _python_requirement(str(raw), rel, f"optional:{group}")
                    if item:
                        deps.append(item)
        elif re.fullmatch(r"requirements[^/]*\.txt", name):
            for raw in text.splitlines():
                item = _python_requirement(raw, rel, "runtime")
                if item:
                    deps.append(item)
        elif name == "package.json":
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                notes.append(f"{rel}: invalid JSON")
                continue
            for block, scope in (("dependencies", "runtime"), ("devDependencies", "dev")):
                for dep, spec in (data.get(block) or {}).items():
                    deps.append(Dependency("npm", str(dep), str(spec), rel, scope))
        elif name.endswith("libs.versions.toml") and tomllib is not None:
            try:
                data = tomllib.loads(text)
            except tomllib.TOMLDecodeError:
                notes.append(f"{rel}: invalid TOML")
                continue
            versions = data.get("versions", {})
            for alias, entry in (data.get("libraries", {}) or {}).items():
                if not isinstance(entry, dict):
                    continue
                module = entry.get("module") or (
                    f"{entry.get('group')}:{entry.get('name')}" if entry.get("group") else alias
                )
                version = entry.get("version")
                if isinstance(version, dict):
                    version = versions.get(version.get("ref"), "")
                deps.append(Dependency("maven", str(module), str(version or "(bom)"), rel))
        elif name == "go.mod":
            for mod, version in re.findall(r"^\s*([\w./-]+\.[\w./-]+)\s+(v[\w.+-]+)", text, re.M):
                deps.append(Dependency("go", mod, version, rel))
        elif name == "Cargo.toml" and tomllib is not None:
            try:
                data = tomllib.loads(text)
            except tomllib.TOMLDecodeError:
                continue
            for dep, spec in (data.get("dependencies", {}) or {}).items():
                version = spec.get("version", "") if isinstance(spec, dict) else spec
                deps.append(Dependency("cargo", dep, str(version), rel))
    unpinned = [dep.as_dict() for dep in deps if not dep.pinned]
    return {
        "dependencies": [dep.as_dict() for dep in deps],
        "count": len(deps),
        "unpinned": len(unpinned),
        "notes": notes,
        "lockfiles": sorted(
            relative_posix(root, path)
            for path in iter_files(root)
            if path.name
            in {
                "poetry.lock",
                "package-lock.json",
                "yarn.lock",
                "pnpm-lock.yaml",
                "Cargo.lock",
                "go.sum",
                "uv.lock",
            }
        ),
    }


def major(version: str) -> int | None:
    match = re.search(r"(\d+)", version)
    return int(match.group(1)) if match else None


def is_major_upgrade(current: str, proposed: str) -> bool:
    old, new = major(current), major(proposed)
    return old is not None and new is not None and new > old


def query_osv(ecosystem: str, name: str, version: str, client: httpx.Client) -> dict[str, object]:
    target = OSV_ECOSYSTEMS.get(ecosystem)
    if target is None:
        raise EngineeringError("ecosystem_unsupported", f"OSV lookup does not cover {ecosystem}")
    try:
        response = client.post(
            OSV_URL,
            json={"package": {"name": name, "ecosystem": target}, "version": version},
        )
    except httpx.HTTPError as exc:
        raise EngineeringError("advisory_lookup_failed", "OSV could not be reached", 502) from exc
    if response.status_code != 200:
        raise EngineeringError(
            "advisory_lookup_failed", f"OSV returned {response.status_code}", 502
        )
    try:
        payload = response.json()
    except json.JSONDecodeError as exc:
        raise EngineeringError("advisory_lookup_failed", "OSV returned invalid JSON", 502) from exc
    vulns = payload.get("vulns", []) if isinstance(payload, dict) else []
    return {
        "source": "osv.dev",
        "advisories": [
            {"id": item.get("id"), "summary": str(item.get("summary") or "")[:200]}
            for item in vulns
            if isinstance(item, dict)
        ],
    }


def assess(
    *,
    ecosystem: str,
    name: str,
    version: str,
    repository: dict[str, object] | None,
    advisories: dict[str, object] | None,
    current_version: str | None,
    existing: list[dict[str, object]],
) -> dict[str, object]:
    """Record the checklist before a dependency is added or upgraded.

    The result is a decision record. ``approved`` is always False here: an
    operator approves; the engine never installs.
    """

    checks: dict[str, object] = {}
    checks["official_repository"] = (
        {"status": "verified", "full_name": repository.get("full_name")}
        if repository and repository.get("full_name")
        else {"status": "not_verified"}
    )
    license_name = repository.get("license") if repository else None
    checks["license"] = (
        {"status": "found", "spdx": license_name}
        if license_name and license_name != "NOASSERTION"
        else {"status": "not_verified"}
    )
    if repository is None:
        checks["maintenance"] = {"status": "not_verified"}
    elif repository.get("archived"):
        checks["maintenance"] = {"status": "archived"}
    else:
        checks["maintenance"] = {"status": "found", "pushed_at": repository.get("pushed_at")}
    if advisories is None:
        checks["security_advisories"] = {"status": "not_checked"}
    else:
        found = advisories.get("advisories", [])
        checks["security_advisories"] = {
            "status": "clear" if not found else "advisories_found",
            "items": found,
        }
    checks["transitive_dependencies"] = {"status": "not_inspected"}
    checks["compatibility"] = {"status": "not_tested_until_sandbox_run"}
    similar = [
        dep
        for dep in existing
        if dep.get("ecosystem") == ecosystem and dep.get("name") == name.lower()
    ]
    checks["existing_equivalent"] = {
        "status": "already_declared" if similar else "operator_review",
        "matches": similar,
    }
    checks["operational_cost"] = {"status": "operator_review"}
    major_upgrade = bool(current_version and is_major_upgrade(current_version, version))
    blockers = [
        key
        for key in ("official_repository", "license", "maintenance", "security_advisories")
        if checks[key].get("status")
        in {"not_verified", "not_checked", "archived", "advisories_found"}  # type: ignore[union-attr]
    ]
    return {
        "ecosystem": ecosystem,
        "name": name,
        "version": version,
        "current_version": current_version,
        "major_upgrade": major_upgrade,
        "requires_explicit_approval": True,
        "checks": checks,
        "blockers": blockers,
        "approved": False,
        "installed": False,
    }
