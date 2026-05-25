from __future__ import annotations

import ast
from dataclasses import dataclass

@dataclass
class ParsedPython:
    """Result of parsing a Python file. None when parse fails."""

    source: str
    tree: ast.Module | None
    parse_error: str | None = None

def parse_python(source: str) -> ParsedPython:
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return ParsedPython(source=source, tree=None, parse_error=str(exc))
    return ParsedPython(source=source, tree=tree)

def top_level_imports(tree: ast.Module) -> list[str]:
    """Return distinct top-level package names imported by the module."""
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                out.add(node.module.split(".")[0])
    return sorted(out)

def attribute_accesses(tree: ast.AST) -> list[str]:
    """Return dotted attribute accesses anywhere in the tree."""
    out: set[str] = set()

    def _flatten(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = _flatten(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    for sub in ast.walk(tree):
        if isinstance(sub, ast.Attribute):
            flat = _flatten(sub)
            if flat:
                out.add(flat)
    return sorted(out)

def call_keywords(tree: ast.AST) -> list[tuple[str, str]]:
    """Return (callee_dotted_name, kwarg_name) pairs across the tree."""
    out: list[tuple[str, str]] = []

    def _flatten(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = _flatten(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    for sub in ast.walk(tree):
        if isinstance(sub, ast.Call):
            callee = _flatten(sub.func)
            if not callee:
                continue
            for kw in sub.keywords:
                if kw.arg:
                    out.append((callee, kw.arg))
    return out

def top_level_assignments(tree: ast.Module) -> list[ast.Assign]:
    """Top-level assignment statements (not inside any function/class)."""
    return [n for n in tree.body if isinstance(n, ast.Assign)]

def references_args_attribute(tree: ast.AST) -> bool:
    """Whether any node in the tree references `args.X` (attribute of `args`)."""
    for sub in ast.walk(tree):
        if (
            isinstance(sub, ast.Attribute)
            and isinstance(sub.value, ast.Name)
            and sub.value.id == "args"
        ):
            return True
    return False

def write_target_strings(tree: ast.AST) -> list[str]:
    """Return string literals that appear as args to open()-like write calls."""
    write_funcs = {
        "open",                # second arg or "w"/"a" mode
        "savetxt", "save", "savez", "savez_compressed",
        "to_csv", "to_json", "to_parquet", "to_pickle", "to_excel",
        "write_text", "write_bytes",
    }
    out: list[str] = []

    def _flatten(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = _flatten(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    for sub in ast.walk(tree):
        if not isinstance(sub, ast.Call):
            continue
        callee = _flatten(sub.func) or ""
        last = callee.split(".")[-1]
        if last not in write_funcs:
            continue
        # Special case: open() needs mode to be a write mode.
        if last == "open":
            mode = "r"
            if len(sub.args) >= 2 and isinstance(sub.args[1], ast.Constant):
                mode = str(sub.args[1].value or "r")
            for kw in sub.keywords:
                if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                    mode = str(kw.value.value or "r")
            if not any(c in mode for c in "wax+"):
                continue
        # First positional arg as a string literal -> capture it.
        if sub.args and isinstance(sub.args[0], ast.Constant):
            val = sub.args[0].value
            if isinstance(val, str):
                out.append(val)
    return out
