import ast
from pathlib import Path

WORKERS_DIR = Path(__file__).parent.parent / "workers"
AI_CLASS = "AIApplication"
GUARDED_ENTRY = "enter_with_ai_migrations_guarded"


def _called_name(node: ast.expr) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _annotated_as_ai(annotation: ast.expr | None) -> bool:
    return annotation is not None and any(
        isinstance(node, ast.Name | ast.Attribute)
        and (node.id if isinstance(node, ast.Name) else node.attr) == AI_CLASS
        for node in ast.walk(annotation)
    )


def _ai_factories(trees: list[ast.Module]) -> set[str]:
    factories = {AI_CLASS}
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and _annotated_as_ai(node.returns):
                factories.add(node.name)
    return factories


def _ai_names(function: ast.AST, factories: set[str]) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.arg) and _annotated_as_ai(node.annotation):
            names.add(node.arg)
        if isinstance(node, ast.Assign) and _called_name(node.value) in factories:
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if _annotated_as_ai(node.annotation) or (
                node.value is not None and _called_name(node.value) in factories
            ):
                names.add(node.target.id)
    return names


def _unguarded_entries(tree: ast.Module, factories: set[str]) -> list[int]:
    lines: list[int] = []
    scopes = [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef))]
    for scope in scopes:
        names = _ai_names(scope, factories)
        for node in ast.walk(scope):
            if not isinstance(node, ast.With):
                continue
            for item in node.items:
                expr = item.context_expr
                if (isinstance(expr, ast.Name) and expr.id in names) or (
                    _called_name(expr) in factories
                ):
                    lines.append(expr.lineno)
    return sorted(set(lines))


def find_unguarded_ai_entries(sources: dict[str, str]) -> list[str]:
    trees = {path: ast.parse(text) for path, text in sources.items()}
    factories = _ai_factories(list(trees.values()))
    return [
        f"{path}:{line}"
        for path, tree in trees.items()
        for line in _unguarded_entries(tree, factories)
    ]


def test_workers_enter_ai_only_under_migrations_guard() -> None:
    sources = {
        str(path.relative_to(WORKERS_DIR.parent)): path.read_text(encoding="utf-8")
        for path in sorted(WORKERS_DIR.rglob("*.py"))
    }

    unguarded = find_unguarded_ai_entries(sources)

    assert unguarded == [], f"with над AIApplication вне {GUARDED_ENTRY}: " + ", ".join(
        unguarded
    )


def test_scanner_catches_bare_ai_entries() -> None:
    source = """
def build_ai() -> AIApplication:
    return AIApplication()

def run(url):
    ai = AIApplication()
    with ai:
        pass
    with enter_with_ai_migrations_guarded(url, ai):
        pass

def consume(ai: AIApplication, url):
    with ai:
        pass

def direct():
    with build_ai(), open("x"):
        pass
"""

    assert find_unguarded_ai_entries({"w.py": source}) == [
        "w.py:7",
        "w.py:13",
        "w.py:17",
    ]
