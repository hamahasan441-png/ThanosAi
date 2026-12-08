"""Static review of a change set. Critical findings block completion until accepted.

Python files are checked with ``ast``; other files with line rules. These are
deterministic checks, not a substitute for a human or model reviewer. The
engine adds an independent model review when a provider is configured.
"""

from __future__ import annotations

import ast
import re
from dataclasses import asdict, dataclass

from ai.engineering.code_index import is_test_path
from ai.engineering.patches import ChangeSet, FileChange

SEVERITIES = ("critical", "major", "minor", "info")

# Changes here need an authorized human, never an agent alone (AGENTS.md, SECURITY_POLICY.md).
PROTECTED = (
    re.compile(r"(^|/)SECURITY_POLICY\.md$"),
    re.compile(r"(^|/)AGENTS\.md$"),
    re.compile(r"(^|/)\.github/workflows/"),
    re.compile(r"(^|/)backend/app/config/settings\.py$"),
    re.compile(r"(^|/)ai/routing/"),
    re.compile(r"(^|/)ai/agents/tools\.py$"),
    re.compile(r"(^|/)ai/engineering/(review|sandbox|paths|gitops)\.py$"),
    re.compile(r"(^|/)(Dockerfile|compose\.ya?ml)$"),
    re.compile(r"(^|/)\.env"),
)
_SECRETS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?i)(password|secret|api_?key|token)\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']"),
)
_VENDOR_SDKS = frozenset({"openai", "anthropic", "google.generativeai", "mistralai", "cohere"})
_LINE_RULES = (
    (re.compile(r"verify\s*=\s*False"), "major", "security", "TLS verification disabled"),
    (re.compile(r"chmod\s+(-R\s+)?777"), "major", "security", "world-writable permissions"),
    (
        re.compile(r"curl[^|\n]*\|\s*(ba)?sh"),
        "critical",
        "security",
        "pipes a download into a shell",
    ),
    (re.compile(r"(?i)\bTODO\b|\bFIXME\b"), "info", "quality", "unfinished marker added"),
)
_TEST_SKIPS = re.compile(
    r"pytest\.mark\.(skip|xfail)|unittest\.skip|@Ignore\b|@Disabled\b|\.skip\(|xit\(|xdescribe\("
)


@dataclass
class Finding:
    severity: str
    category: str
    path: str
    line: int | None
    message: str
    rule: str
    accepted: bool = False

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _added_lines(change: FileChange) -> list[tuple[int, str]]:
    before = set((change.before or "").splitlines())
    rows = []
    for number, line in enumerate((change.after or "").splitlines(), start=1):
        if line not in before:
            rows.append((number, line))
    return rows


def _python_findings(change: FileChange) -> list[Finding]:
    findings: list[Finding] = []
    try:
        tree = ast.parse(change.after or "", filename=change.path)
    except SyntaxError as exc:
        return [
            Finding(
                "critical",
                "correctness",
                change.path,
                exc.lineno,
                f"syntax error: {exc.msg}",
                "python_syntax",
            )
        ]
    added = {number for number, _ in _added_lines(change)}
    for node in ast.walk(tree):
        line = getattr(node, "lineno", None)
        if line not in added:
            continue
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func)
            if name in {"eval", "exec"}:
                findings.append(
                    Finding(
                        "critical",
                        "security",
                        change.path,
                        line,
                        f"{name}() on dynamic input",
                        "dynamic_eval",
                    )
                )
            if name in {"os.system", "os.popen"}:
                findings.append(
                    Finding(
                        "major", "security", change.path, line, f"{name} runs a shell", "shell_exec"
                    )
                )
            if name in {"pickle.loads", "pickle.load", "marshal.loads"}:
                findings.append(
                    Finding(
                        "major",
                        "security",
                        change.path,
                        line,
                        "unsafe deserialization",
                        "unsafe_deserialization",
                    )
                )
            if name == "yaml.load" and not any(
                kw.arg == "Loader" and "Safe" in ast.unparse(kw.value) for kw in node.keywords
            ):
                findings.append(
                    Finding(
                        "major",
                        "security",
                        change.path,
                        line,
                        "yaml.load without SafeLoader",
                        "unsafe_yaml",
                    )
                )
            for keyword in node.keywords:
                if (
                    keyword.arg == "shell"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value is True
                ):
                    findings.append(
                        Finding(
                            "critical",
                            "security",
                            change.path,
                            line,
                            "subprocess with shell=True",
                            "shell_true",
                        )
                    )
            if (
                name.endswith(".execute")
                and node.args
                and isinstance(node.args[0], (ast.JoinedStr, ast.BinOp))
            ):
                findings.append(
                    Finding(
                        "critical",
                        "security",
                        change.path,
                        line,
                        "SQL built by string formatting",
                        "sql_injection",
                    )
                )
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            findings.append(
                Finding(
                    "minor", "quality", change.path, line, "bare except hides errors", "bare_except"
                )
            )
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            for name in names:
                if name.split(".")[0] in {
                    item.split(".")[0] for item in _VENDOR_SDKS
                } and not change.path.startswith("ai/providers/"):
                    findings.append(
                        Finding(
                            "major",
                            "architecture",
                            change.path,
                            line,
                            f"vendor SDK `{name}` imported outside ai/providers",
                            "vendor_coupling",
                        )
                    )
    return findings


def _test_findings(change: FileChange) -> list[Finding]:
    findings: list[Finding] = []
    if change.action == "delete":
        return [
            Finding(
                "critical", "tests", change.path, None, "a test file was deleted", "test_deleted"
            )
        ]
    before, after = change.before or "", change.after or ""
    removed_asserts = before.count("assert") - after.count("assert")
    if change.before is not None and removed_asserts > 0:
        findings.append(
            Finding(
                "critical",
                "tests",
                change.path,
                None,
                f"{removed_asserts} assertion(s) removed",
                "assertions_removed",
            )
        )
    before_tests = set(re.findall(r"^\s*(?:async\s+)?def (test\w*)", before, re.M))
    after_tests = set(re.findall(r"^\s*(?:async\s+)?def (test\w*)", after, re.M))
    for gone in sorted(before_tests - after_tests):
        findings.append(
            Finding("critical", "tests", change.path, None, f"test {gone} removed", "test_removed")
        )
    for number, line in _added_lines(change):
        if _TEST_SKIPS.search(line):
            findings.append(
                Finding(
                    "critical",
                    "tests",
                    change.path,
                    number,
                    "test skipped or marked expected-fail",
                    "test_skipped",
                )
            )
        if re.search(r"^\s*assert\s+(True|1)\s*$", line):
            findings.append(
                Finding(
                    "critical",
                    "tests",
                    change.path,
                    number,
                    "assertion that cannot fail",
                    "vacuous_assert",
                )
            )
    return findings


def review(
    change_set: ChangeSet, *, new_cycles: list[list[str]] | None = None
) -> dict[str, object]:
    findings: list[Finding] = []
    for change in change_set.changes:
        if any(pattern.search(change.path) for pattern in PROTECTED) or (
            change.moved_from and any(pattern.search(change.moved_from) for pattern in PROTECTED)
        ):
            findings.append(
                Finding(
                    "critical",
                    "policy",
                    change.path,
                    None,
                    "protected path: needs an authorized reviewer",
                    "protected_path",
                )
            )
        for number, line in _added_lines(change):
            for pattern in _SECRETS:
                if pattern.search(line):
                    findings.append(
                        Finding(
                            "critical",
                            "security",
                            change.path,
                            number,
                            "possible secret in added line",
                            "secret",
                        )
                    )
                    break
            for rule, severity, category, message in _LINE_RULES:
                if rule.search(line):
                    findings.append(
                        Finding(severity, category, change.path, number, message, "line_rule")
                    )
        if change.path.endswith(".py") and change.after is not None:
            findings.extend(_python_findings(change))
        if is_test_path(change.path) or re.search(r"(Test|Spec)\.(kt|java|ts|js)$", change.path):
            findings.extend(_test_findings(change))
        if change.action == "modify":
            added, removed = change.stats()
            total = max(len((change.before or "").splitlines()), 1)
            if removed > 40 and removed / total > 0.6:
                findings.append(
                    Finding(
                        "minor",
                        "quality",
                        change.path,
                        None,
                        "most of the file was rewritten; prefer a focused patch",
                        "broad_rewrite",
                    )
                )
    for cycle in new_cycles or []:
        findings.append(
            Finding(
                "major",
                "architecture",
                cycle[0],
                None,
                f"new import cycle: {' -> '.join(cycle)}",
                "import_cycle",
            )
        )
    findings.sort(key=lambda item: (SEVERITIES.index(item.severity), item.path, item.line or 0))
    return summarize(findings)


def summarize(findings: list[Finding]) -> dict[str, object]:
    counts = {severity: 0 for severity in SEVERITIES}
    for item in findings:
        counts[item.severity] += 1
    blocking = [item for item in findings if item.severity == "critical" and not item.accepted]
    return {
        "findings": [item.as_dict() for item in findings],
        "counts": counts,
        "blocking": len(blocking),
        "method": "static rules (ast for Python, line rules elsewhere)",
    }
