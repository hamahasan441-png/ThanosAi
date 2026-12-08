"""Repository intelligence. Detectors read files; each finding names the file it came from.

Detection is not the same as code understanding. Only Python gets a symbol
index in this phase (see ``code_index``). Other languages are counted and
their build, framework, and test tooling detected from manifests.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ai.engineering.paths import iter_files, relative_posix

LANGUAGES: dict[str, str] = {
    ".py": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".java": "Java",
    ".c": "C",
    ".h": "C",
    ".cc": "C++",
    ".cpp": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".go": "Go",
    ".rs": "Rust",
    ".php": "PHP",
    ".rb": "Ruby",
    ".swift": "Swift",
    ".sql": "SQL",
    ".ps1": "PowerShell",
    ".psm1": "PowerShell",
    ".sh": "Bash",
    ".bash": "Bash",
    ".dart": "Dart",
}
# Languages with a parser-backed symbol index in this build.
INDEXED_LANGUAGES = frozenset({"Python"})
_MAX_READ = 400_000


@dataclass(frozen=True)
class Finding:
    category: str
    name: str
    evidence: str

    def as_dict(self) -> dict[str, str]:
        return {"category": self.category, "name": self.name, "evidence": self.evidence}


class RepoView:
    """Cached, size-limited reads of one repository tree."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.files = iter_files(root)
        self.paths = [relative_posix(root, path) for path in self.files]
        self._text: dict[str, str] = {}

    def text(self, rel: str) -> str:
        if rel not in self._text:
            path = self.root / rel
            try:
                raw = path.read_bytes()[:_MAX_READ]
            except OSError:
                raw = b""
            self._text[rel] = raw.decode("utf-8", errors="replace")
        return self._text[rel]

    def named(self, *names: str) -> list[str]:
        wanted = set(names)
        return [rel for rel in self.paths if rel.rsplit("/", 1)[-1] in wanted]

    def matching(self, pattern: str) -> list[str]:
        compiled = re.compile(pattern)
        return [rel for rel in self.paths if compiled.search(rel)]


Detector = Callable[[RepoView], list[Finding]]


def _contains(view: RepoView, files: list[str], needle: str, *, flags: int = re.I) -> str | None:
    compiled = re.compile(needle, flags)
    for rel in files:
        if compiled.search(view.text(rel)):
            return rel
    return None


def _python_manifests(view: RepoView) -> list[str]:
    return view.named("pyproject.toml", "setup.py", "setup.cfg", "Pipfile") + view.matching(
        r"(^|/)requirements[^/]*\.txt$"
    )


def _package_json(view: RepoView) -> list[tuple[str, dict[str, object]]]:
    found = []
    for rel in view.named("package.json"):
        try:
            data = json.loads(view.text(rel))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            found.append((rel, data))
    return found


def _js_deps(data: dict[str, object]) -> set[str]:
    names: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        block = data.get(key)
        if isinstance(block, dict):
            names.update(str(name) for name in block)
    return names


def _gradle(view: RepoView) -> list[str]:
    return view.matching(r"(^|/)(build|settings)\.gradle(\.kts)?$") + view.matching(
        r"libs\.versions\.toml$"
    )


def detect_build_systems(view: RepoView) -> list[Finding]:
    rules = (
        ("pyproject.toml", "Python packaging (pyproject)"),
        ("setup.py", "setuptools"),
        ("Pipfile", "Pipenv"),
        ("poetry.lock", "Poetry"),
        ("package.json", "npm"),
        ("yarn.lock", "Yarn"),
        ("pnpm-lock.yaml", "pnpm"),
        ("pom.xml", "Maven"),
        ("go.mod", "Go modules"),
        ("Cargo.toml", "Cargo"),
        ("composer.json", "Composer"),
        ("Gemfile", "Bundler"),
        ("Package.swift", "Swift Package Manager"),
        ("CMakeLists.txt", "CMake"),
        ("Makefile", "Make"),
        ("pubspec.yaml", "Flutter/Dart pub"),
    )
    findings = []
    for name, label in rules:
        hits = view.named(name)
        if hits:
            findings.append(Finding("build_system", label, hits[0]))
    gradle = view.matching(r"(^|/)(build|settings)\.gradle(\.kts)?$")
    if gradle:
        findings.append(Finding("build_system", "Gradle", gradle[0]))
    dotnet = view.matching(r"\.(csproj|sln|fsproj)$")
    if dotnet:
        findings.append(Finding("build_system", ".NET (MSBuild)", dotnet[0]))
    requirements = view.matching(r"(^|/)requirements[^/]*\.txt$")
    if requirements:
        findings.append(Finding("build_system", "pip requirements", requirements[0]))
    return findings


def detect_frameworks(view: RepoView) -> list[Finding]:
    findings: list[Finding] = []
    python = _python_manifests(view)
    for needle, label in (
        (r"\bfastapi\b", "FastAPI"),
        (r"\bdjango\b", "Django"),
        (r"\bflask\b", "Flask"),
    ):
        hit = _contains(view, python, needle)
        if hit:
            findings.append(Finding("framework", label, hit))
    for rel, data in _package_json(view):
        deps = _js_deps(data)
        for dep, label in (
            ("react", "React"),
            ("next", "Next.js"),
            ("express", "Express"),
            ("electron", "Electron"),
        ):
            if dep in deps:
                findings.append(Finding("framework", label, rel))
        findings.append(Finding("framework", "Node.js", rel))
    gradle = _gradle(view)
    for needle, label in (
        (r"com\.android\.(application|library)|libs\.plugins\.android", "Android"),
        (r"compose\s*=\s*true|androidx\.compose|compose-bom", "Jetpack Compose"),
        (r"org\.springframework\.boot", "Spring Boot"),
    ):
        hit = _contains(view, gradle, needle)
        if hit:
            findings.append(Finding("framework", label, hit))
    pom = _contains(view, view.named("pom.xml"), r"spring-boot")
    if pom and not any(item.name == "Spring Boot" for item in findings):
        findings.append(Finding("framework", "Spring Boot", pom))
    aspnet = _contains(view, view.matching(r"\.csproj$"), r"Microsoft\.NET\.Sdk\.Web|AspNetCore")
    if aspnet:
        findings.append(Finding("framework", "ASP.NET Core", aspnet))
    flutter = _contains(view, view.named("pubspec.yaml"), r"^\s*flutter\s*:", flags=re.M)
    if flutter:
        findings.append(Finding("framework", "Flutter", flutter))
    qt = _contains(view, view.named("CMakeLists.txt") + view.matching(r"\.pro$"), r"\bQt[56]?\b")
    if qt:
        findings.append(Finding("framework", "Qt", qt))
    docker = view.matching(r"(^|/)(Dockerfile[^/]*|[^/]*\.Dockerfile)$") + view.matching(
        r"(^|/)(docker-)?compose[^/]*\.ya?ml$"
    )
    if docker:
        findings.append(Finding("platform", "Docker", docker[0]))
    k8s = _contains(
        view,
        [rel for rel in view.paths if rel.endswith((".yaml", ".yml"))][:400],
        r"^kind:\s*(Deployment|StatefulSet|DaemonSet|Service|Ingress)\b",
        flags=re.M,
    )
    if k8s and _contains(view, [k8s], r"^apiVersion:", flags=re.M):
        findings.append(Finding("platform", "Kubernetes", k8s))
    return findings


def detect_test_frameworks(view: RepoView) -> list[Finding]:
    findings: list[Finding] = []
    python_tests = view.matching(r"(^|/)(test_[^/]+|[^/]+_test)\.py$")
    pytest_cfg = _contains(view, _python_manifests(view) + view.named("pytest.ini"), r"pytest")
    if python_tests and (pytest_cfg or view.named("conftest.py")):
        findings.append(Finding("test_framework", "pytest", pytest_cfg or python_tests[0]))
    elif python_tests:
        findings.append(Finding("test_framework", "unittest or pytest", python_tests[0]))
    for rel, data in _package_json(view):
        deps = _js_deps(data)
        for dep, label in (("jest", "Jest"), ("vitest", "Vitest"), ("mocha", "Mocha")):
            if dep in deps:
                findings.append(Finding("test_framework", label, rel))
        if "@playwright/test" in deps:
            findings.append(Finding("test_framework", "Playwright Test", rel))
    junit = _contains(view, _gradle(view) + view.named("pom.xml"), r"junit")
    if junit:
        findings.append(Finding("test_framework", "JUnit", junit))
    android_tests = view.matching(r"/src/(androidTest)/")
    if android_tests:
        findings.append(Finding("test_framework", "Android instrumented", android_tests[0]))
    go_tests = view.matching(r"_test\.go$")
    if go_tests:
        findings.append(Finding("test_framework", "go test", go_tests[0]))
    if view.named("Cargo.toml"):
        findings.append(Finding("test_framework", "cargo test", view.named("Cargo.toml")[0]))
    xunit = _contains(view, view.matching(r"\.csproj$"), r"xunit|nunit|MSTest")
    if xunit:
        findings.append(Finding("test_framework", ".NET test SDK", xunit))
    return findings


def detect_ci(view: RepoView) -> list[Finding]:
    findings = [
        Finding("ci", "GitHub Actions", rel)
        for rel in view.matching(r"^\.github/workflows/[^/]+\.ya?ml$")
    ]
    for name, label in (
        (".gitlab-ci.yml", "GitLab CI"),
        ("Jenkinsfile", "Jenkins"),
        ("azure-pipelines.yml", "Azure Pipelines"),
    ):
        findings.extend(Finding("ci", label, rel) for rel in view.named(name))
    return findings


def detect_entry_points(view: RepoView) -> list[Finding]:
    findings: list[Finding] = []
    for rel in view.matching(r"\.py$"):
        text = view.text(rel)
        if re.search(r"^\s*\w+\s*=\s*FastAPI\(", text, re.M):
            findings.append(Finding("entry_point", "FastAPI application", rel))
        elif re.search(r"^if __name__ == [\"']__main__[\"']:", text, re.M):
            findings.append(Finding("entry_point", "Python script", rel))
        elif rel.endswith(("manage.py", "wsgi.py", "asgi.py")):
            findings.append(Finding("entry_point", "Python web server", rel))
    for rel in view.named("AndroidManifest.xml"):
        if "android.intent.action.MAIN" in view.text(rel):
            findings.append(Finding("entry_point", "Android launcher activity", rel))
    for rel, data in _package_json(view):
        if data.get("main"):
            findings.append(Finding("entry_point", f"Node main {data['main']}", rel))
    for rel in view.matching(r"(^|/)main\.(go|rs|c|cpp|kt)$"):
        findings.append(Finding("entry_point", "main file", rel))
    return findings[:50]


def detect_data_and_contracts(view: RepoView) -> list[Finding]:
    findings: list[Finding] = []
    for rel in view.matching(r"(^|/)(alembic|migrations)/versions/[^/]+\.py$"):
        findings.append(Finding("database", "Alembic migration", rel))
    for rel in view.matching(r"\.sql$")[:20]:
        findings.append(Finding("database", "SQL file", rel))
    for rel in view.matching(r"(^|/)schema\.prisma$"):
        findings.append(Finding("database", "Prisma schema", rel))
    for rel in view.matching(r"(^|/)(openapi|swagger)[^/]*\.(json|ya?ml)$"):
        findings.append(Finding("api_contract", "OpenAPI document", rel))
    for rel in view.matching(r"\.proto$"):
        findings.append(Finding("api_contract", "Protocol Buffers", rel))
    return findings


def detect_configuration(view: RepoView) -> list[Finding]:
    findings: list[Finding] = []
    for rel in view.paths:
        name = rel.rsplit("/", 1)[-1]
        if name in {".env.example", ".env.sample"}:
            findings.append(Finding("configuration", "environment template", rel))
        elif rel.count("/") == 0 and name.endswith((".toml", ".ini", ".cfg")):
            findings.append(Finding("configuration", "root config", rel))
        elif name in {"gradle.properties", "application.yml", "application.properties"}:
            findings.append(Finding("configuration", "framework config", rel))
        if name == ".env":
            # Named, never read.
            findings.append(Finding("configuration", "secret file present (not read)", rel))
    return findings[:60]


def detect_documentation(view: RepoView) -> list[Finding]:
    docs = [rel for rel in view.paths if rel.lower().endswith((".md", ".rst", ".adoc"))]
    return [Finding("documentation", "document", rel) for rel in docs[:80]]


DETECTORS: dict[str, Detector] = {
    "build_systems": detect_build_systems,
    "frameworks": detect_frameworks,
    "test_frameworks": detect_test_frameworks,
    "ci": detect_ci,
    "entry_points": detect_entry_points,
    "data_and_contracts": detect_data_and_contracts,
    "configuration": detect_configuration,
    "documentation": detect_documentation,
}


def language_counts(view: RepoView) -> dict[str, dict[str, object]]:
    counts: dict[str, dict[str, object]] = {}
    for rel in view.paths:
        suffix = Path(rel).suffix.lower()
        language = LANGUAGES.get(suffix)
        if language is None:
            continue
        row = counts.setdefault(
            language,
            {"files": 0, "symbol_index": "ast" if language in INDEXED_LANGUAGES else "none"},
        )
        row["files"] = int(row["files"]) + 1  # type: ignore[call-overload]
    return dict(sorted(counts.items(), key=lambda item: -int(item[1]["files"])))  # type: ignore[call-overload]


def profile(root: Path, *, git: dict[str, object] | None = None) -> dict[str, object]:
    view = RepoView(root)
    result: dict[str, object] = {
        "files": len(view.paths),
        "languages": language_counts(view),
        "indexed_languages": sorted(INDEXED_LANGUAGES),
        "git": git or {},
    }
    for key, detector in DETECTORS.items():
        result[key] = [finding.as_dict() for finding in detector(view)]
    result["architecture"] = _architecture(view)
    return result


def _architecture(view: RepoView) -> list[dict[str, object]]:
    """Top-level folders with their dominant language. Descriptive, not a judgement."""

    groups: dict[str, dict[str, int]] = {}
    for rel in view.paths:
        top = rel.split("/", 1)[0] if "/" in rel else "."
        language = LANGUAGES.get(Path(rel).suffix.lower())
        if language is None:
            continue
        groups.setdefault(top, {})
        groups[top][language] = groups[top].get(language, 0) + 1
    rows = []
    for top, langs in sorted(groups.items()):
        dominant = max(langs.items(), key=lambda item: item[1])
        rows.append(
            {"path": top, "dominant_language": dominant[0], "source_files": sum(langs.values())}
        )
    return rows
