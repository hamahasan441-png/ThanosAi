"""Python code index built with the standard-library ``ast`` parser.

Call edges are name-based: ``callers("save")`` finds call sites whose callee
is named ``save``. Types are not resolved, so results are labelled
``resolution="name"``. Other languages are not indexed here (see the Phase 07
decision on tree-sitter in docs/SOFTWARE_ENGINEERING_ENGINE.md).
"""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ai.engineering.paths import iter_files, relative_posix

_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
_MAX_FILE = 1_000_000
_TOKEN = re.compile(r"[A-Za-z][a-z0-9]*|[0-9]+")
_STOP = frozenset(
    {
        "the",
        "and",
        "for",
        "which",
        "where",
        "what",
        "who",
        "how",
        "does",
        "this",
        "that",
        "module",
        "file",
        "files",
        "implemented",
        "defined",
        "code",
        "function",
        "class",
        "calls",
        "call",
        "controls",
        "control",
        "with",
        "from",
        "into",
        "are",
    }
)


def _tokens(text: str) -> set[str]:
    words: set[str] = set()
    for part in re.split(r"[^A-Za-z0-9]+", text):
        for token in _TOKEN.findall(part):
            lowered = token.lower()
            if len(lowered) > 2:
                words.add(lowered)
                if lowered.endswith("s") and len(lowered) > 4:
                    words.add(lowered[:-1])
    return words


@dataclass
class Symbol:
    name: str
    qualname: str
    kind: str
    path: str
    line: int
    end_line: int
    doc: str = ""
    decorators: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "qualname": self.qualname,
            "kind": self.kind,
            "path": self.path,
            "line": self.line,
            "end_line": self.end_line,
        }


@dataclass
class FileIndex:
    path: str
    module: str
    sha256: str
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    calls: list[tuple[str, str, int]] = field(default_factory=list)  # (caller, callee, line)
    names_used: set[str] = field(default_factory=set)
    routes: list[dict[str, object]] = field(default_factory=list)
    models: list[dict[str, object]] = field(default_factory=list)
    function_shapes: list[tuple[str, str, int]] = field(default_factory=list)
    parse_error: str | None = None


def module_name(rel: str) -> str:
    parts = rel[:-3].split("/") if rel.endswith(".py") else rel.split("/")
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def is_test_path(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py") or "/tests/" in f"/{rel}"


class _Visitor(ast.NodeVisitor):
    def __init__(self, index: FileIndex, package: str) -> None:
        self.index = index
        self.package = package
        self.scope: list[str] = []

    def _qual(self, name: str) -> str:
        return ".".join([*self.scope, name])

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.index.imports.append(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        base = node.module or ""
        if node.level:
            pkg_parts = self.package.split(".") if self.package else []
            keep = len(pkg_parts) - (node.level - 1)
            prefix = ".".join(pkg_parts[: max(keep, 0)])
            base = f"{prefix}.{base}".strip(".") if base else prefix
        if base:
            self.index.imports.append(base)
        for alias in node.names:
            if alias.name != "*" and base:
                self.index.imports.append(f"{base}.{alias.name}")
            self.index.names_used.add(alias.name)

    def _decorators(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> list[str]:
        return [ast.unparse(item) for item in node.decorator_list]

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        kind = "method" if self.scope and self.scope[-1][:1].isupper() else "function"
        if isinstance(node, ast.AsyncFunctionDef):
            kind = f"async_{kind}"
        decorators = self._decorators(node)
        symbol = Symbol(
            node.name,
            self._qual(node.name),
            kind,
            self.index.path,
            node.lineno,
            getattr(node, "end_lineno", node.lineno) or node.lineno,
            ast.get_docstring(node) or "",
            decorators,
        )
        self.index.symbols.append(symbol)
        for decorator in node.decorator_list:
            self._route(decorator, symbol)
        body = ast.Module(body=node.body, type_ignores=[])
        size = sum(1 for _ in ast.walk(body))
        if size >= 25:
            shape = hashlib.sha256(_shape(body).encode()).hexdigest()[:16]
            self.index.function_shapes.append((symbol.qualname, shape, size))
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        symbol = Symbol(
            node.name,
            self._qual(node.name),
            "class",
            self.index.path,
            node.lineno,
            getattr(node, "end_lineno", node.lineno) or node.lineno,
            ast.get_docstring(node) or "",
            self._decorators(node),
        )
        self.index.symbols.append(symbol)
        for item in node.body:
            if (
                isinstance(item, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "__tablename__" for t in item.targets)
                and isinstance(item.value, ast.Constant)
            ):
                self.index.models.append(
                    {"class": symbol.qualname, "table": item.value.value, "line": node.lineno}
                )
        for base in node.bases:
            self.index.names_used.add(ast.unparse(base).split(".")[-1])
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_Call(self, node: ast.Call) -> None:
        callee = _callee(node.func)
        if callee:
            caller = ".".join(self.scope) or "<module>"
            self.index.calls.append((caller, callee, node.lineno))
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        self.index.names_used.add(node.id)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        self.index.names_used.add(node.attr)
        self.generic_visit(node)

    def _route(self, decorator: ast.expr, symbol: Symbol) -> None:
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            return
        method = decorator.func.attr.lower()
        if method not in _HTTP_METHODS and method not in {"route", "api_route", "websocket"}:
            return
        path = None
        if decorator.args and isinstance(decorator.args[0], ast.Constant):
            path = decorator.args[0].value
        if not isinstance(path, str):
            return
        self.index.routes.append(
            {
                "method": method.upper(),
                "path": path,
                "router": ast.unparse(decorator.func.value),
                "function": symbol.qualname,
                "line": symbol.line,
            }
        )


def _callee(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _shape(node: ast.AST) -> str:
    """AST dump with identifiers and constants removed, for structural duplicates."""

    parts: list[str] = []
    for item in ast.walk(node):
        parts.append(type(item).__name__)
    return ",".join(parts)


def index_file(root: Path, path: Path) -> FileIndex | None:
    rel = relative_posix(root, path)
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) > _MAX_FILE:
        return None
    digest = hashlib.sha256(raw).hexdigest()
    module = module_name(rel)
    package = module if rel.endswith("__init__.py") else module.rpartition(".")[0]
    index = FileIndex(rel, module, digest)
    try:
        tree = ast.parse(raw.decode("utf-8", errors="replace"), filename=rel)
    except SyntaxError as exc:
        index.parse_error = f"SyntaxError line {exc.lineno}: {exc.msg}"
        return index
    _Visitor(index, package).visit(tree)
    return index


@dataclass
class RepoIndex:
    root: str
    commit: str | None
    built_at: str
    files: dict[str, FileIndex]
    skipped_languages: dict[str, int]

    # -- lookups -----------------------------------------------------------

    def _module_to_path(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for rel, item in self.files.items():
            mapping[item.module] = rel
        return mapping

    def resolve_module(self, name: str) -> str | None:
        """Map an imported dotted name to a repository file by exact or suffix match."""

        mapping = self._module_to_path()
        candidates = [name]
        parts = name.split(".")
        while len(parts) > 1:
            parts = parts[:-1]
            candidates.append(".".join(parts))
        for candidate in candidates:
            if candidate in mapping:
                return mapping[candidate]
            suffix = [mod for mod in mapping if mod.endswith(f".{candidate}")]
            if len(suffix) == 1:
                return mapping[suffix[0]]
            if len(suffix) > 1:
                return mapping[min(suffix, key=len)]
        return None

    def import_graph(self) -> dict[str, set[str]]:
        graph: dict[str, set[str]] = {}
        for rel, item in self.files.items():
            targets = set()
            for name in item.imports:
                target = self.resolve_module(name)
                if target and target != rel:
                    targets.add(target)
            graph[rel] = targets
        return graph

    def definitions(self, name: str) -> list[dict[str, object]]:
        hits = []
        for item in self.files.values():
            for symbol in item.symbols:
                if symbol.name == name or symbol.qualname == name:
                    hits.append(symbol.as_dict())
        return hits

    def callers(self, name: str) -> list[dict[str, object]]:
        short = name.split(".")[-1]
        hits = []
        for rel, item in self.files.items():
            for caller, callee, line in item.calls:
                if callee == short:
                    hits.append({"path": rel, "caller": caller, "line": line, "resolution": "name"})
        return hits

    def dependents(self, rel: str, *, transitive: bool = False) -> list[str]:
        graph = self.import_graph()
        reverse: dict[str, set[str]] = {}
        for src, targets in graph.items():
            for target in targets:
                reverse.setdefault(target, set()).add(src)
        found: set[str] = set()
        frontier = [rel]
        while frontier:
            current = frontier.pop()
            for src in reverse.get(current, set()):
                if src not in found:
                    found.add(src)
                    if transitive:
                        frontier.append(src)
        found.discard(rel)
        return sorted(found)

    def tests_for(self, rel: str) -> list[str]:
        """Test files that import ``rel`` directly or through other modules."""

        if is_test_path(rel):
            return [rel]
        return [path for path in self.dependents(rel, transitive=True) if is_test_path(path)]

    def routes(self) -> list[dict[str, object]]:
        return [
            dict(route, path_file=rel) for rel, item in self.files.items() for route in item.routes
        ]

    def models(self) -> list[dict[str, object]]:
        return [dict(model, path=rel) for rel, item in self.files.items() for model in item.models]

    def cycles(self) -> list[list[str]]:
        graph = self.import_graph()
        index_of: dict[str, int] = {}
        low: dict[str, int] = {}
        stack: list[str] = []
        on_stack: set[str] = set()
        result: list[list[str]] = []
        counter = [0]

        def strong(node: str) -> None:
            # Iterative Tarjan to avoid recursion limits on large graphs.
            work = [(node, iter(sorted(graph.get(node, ()))))]
            index_of[node] = low[node] = counter[0]
            counter[0] += 1
            stack.append(node)
            on_stack.add(node)
            while work:
                current, children = work[-1]
                advanced = False
                for child in children:
                    if child not in index_of:
                        index_of[child] = low[child] = counter[0]
                        counter[0] += 1
                        stack.append(child)
                        on_stack.add(child)
                        work.append((child, iter(sorted(graph.get(child, ())))))
                        advanced = True
                        break
                    if child in on_stack:
                        low[current] = min(low[current], index_of[child])
                if advanced:
                    continue
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[current])
                if low[current] == index_of[current]:
                    component = []
                    while True:
                        item = stack.pop()
                        on_stack.discard(item)
                        component.append(item)
                        if item == current:
                            break
                    if len(component) > 1:
                        result.append(sorted(component))

        for node in sorted(graph):
            if node not in index_of:
                strong(node)
        return sorted(result)

    def duplicates(self) -> list[dict[str, object]]:
        groups: dict[str, list[dict[str, object]]] = {}
        for rel, item in self.files.items():
            for qualname, shape, size in item.function_shapes:
                groups.setdefault(shape, []).append(
                    {"path": rel, "function": qualname, "nodes": size}
                )
        return [
            {"shape": shape, "members": members}
            for shape, members in sorted(groups.items())
            if len(members) > 1
        ]

    def dead_code_candidates(self) -> list[dict[str, object]]:
        """Top-level functions and classes whose name is not used anywhere else.

        Candidates only: reflection, string lookups, framework registration, and
        external callers are invisible to this check.
        """

        used: dict[str, int] = {}
        for item in self.files.values():
            for name in item.names_used:
                used[name] = used.get(name, 0) + 1
        found = []
        for rel, item in self.files.items():
            if is_test_path(rel) or "/versions/" in rel:
                continue
            for symbol in item.symbols:
                if "." in symbol.qualname or symbol.name.startswith("__"):
                    continue
                if symbol.decorators or symbol.name.startswith("test"):
                    continue
                if used.get(symbol.name, 0) == 0:
                    found.append({**symbol.as_dict(), "confidence": "candidate"})
        return found

    def search(self, query: str, *, limit: int = 10) -> list[dict[str, object]]:
        """Rank symbols by shared tokens with names, docstrings, and paths."""

        wanted = _tokens(query) - _STOP
        if not wanted:
            return []
        scored = []
        for rel, item in self.files.items():
            path_tokens = _tokens(rel)
            for symbol in item.symbols:
                name_tokens = _tokens(symbol.qualname)
                doc_tokens = _tokens(symbol.doc[:400])
                score = (
                    3 * len(wanted & name_tokens)
                    + 2 * len(wanted & path_tokens)
                    + len(wanted & doc_tokens)
                    + sum(
                        1
                        for token in wanted
                        for other in name_tokens
                        if len(token) > 3 and token != other and (token in other or other in token)
                    )
                )
                if score and is_test_path(rel) and "test" not in wanted:
                    score -= 2
                if score > 0:
                    scored.append((score, symbol))
        scored.sort(key=lambda pair: (-pair[0], pair[1].path, pair[1].line))
        return [
            {**symbol.as_dict(), "score": score, "method": "symbol_token_match"}
            for score, symbol in scored[:limit]
        ]

    def impact(self, target: str) -> dict[str, object]:
        """What may break if ``target`` (a file path or symbol name) changes."""

        if target in self.files:
            files = [target]
            definitions: list[dict[str, object]] = []
            callers: list[dict[str, object]] = []
        else:
            definitions = self.definitions(target)
            files = sorted({str(item["path"]) for item in definitions})
            callers = self.callers(target)
        dependents = sorted({dep for rel in files for dep in self.dependents(rel, transitive=True)})
        tests = sorted({test for rel in files for test in self.tests_for(rel)})
        return {
            "target": target,
            "definitions": definitions,
            "callers": callers,
            "dependent_files": dependents,
            "tests": tests,
            "resolution": "name and import graph; types are not resolved",
        }

    def stale_files(self, root: Path) -> dict[str, list[str]]:
        current = {
            relative_posix(root, path): path for path in iter_files(root) if path.suffix == ".py"
        }
        changed = []
        for rel, item in self.files.items():
            path = current.get(rel)
            if path is None:
                continue
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                continue
            if digest != item.sha256:
                changed.append(rel)
        return {
            "changed": sorted(changed),
            "added": sorted(set(current) - set(self.files)),
            "removed": sorted(set(self.files) - set(current)),
        }

    def summary(self) -> dict[str, object]:
        return {
            "commit": self.commit,
            "built_at": self.built_at,
            "python_files": len(self.files),
            "symbols": sum(len(item.symbols) for item in self.files.values()),
            "routes": sum(len(item.routes) for item in self.files.values()),
            "models": sum(len(item.models) for item in self.files.values()),
            "parse_errors": [
                {"path": rel, "error": item.parse_error}
                for rel, item in self.files.items()
                if item.parse_error
            ],
            "not_indexed_files": self.skipped_languages,
            "parser": "python-ast",
        }


def build_index(root: Path, *, commit: str | None = None) -> RepoIndex:
    from ai.engineering.repository import INDEXED_LANGUAGES, LANGUAGES

    files: dict[str, FileIndex] = {}
    skipped: dict[str, int] = {}
    for path in iter_files(root):
        language = LANGUAGES.get(path.suffix.lower())
        if path.suffix == ".py":
            item = index_file(root, path)
            if item is not None:
                files[item.path] = item
        elif language and language not in INDEXED_LANGUAGES:
            skipped[language] = skipped.get(language, 0) + 1
    built = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return RepoIndex(str(root), commit, built, files, skipped)
