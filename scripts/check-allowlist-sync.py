#!/usr/bin/env python3
"""Verify that TypeScript and Python model allowlists remain identical."""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

TS_ALLOWLIST_REL = Path("packages/config/src/model-allowlist.ts")
API_SETTINGS_REL = Path("services/api/app/config/settings.py")
DOC_CONFIG_REL = Path("services/doc/app/config.py")


def _extract_ts_const_array(source: str, name: str) -> set[str]:
    pattern = re.compile(
        rf"export\s+const\s+{re.escape(name)}\s*=\s*\[(.*?)\]\s*as\s+const",
        re.DOTALL,
    )
    match = pattern.search(source)
    if match is None:
        msg = f"Could not locate TS array '{name}'."
        raise ValueError(msg)
    # Comments are matched before strings, so a commented-out model is not counted.
    tokens = re.finditer(r"//[^\n]*|/\*.*?\*/|\"([^\"]+)\"|'([^']+)'", match.group(1), re.DOTALL)
    models = {value for token in tokens if (value := token.group(1) or token.group(2))}
    if not models:
        msg = f"TS array '{name}' has no entries."
        raise ValueError(msg)
    return models


def _resolve_py_string(node: ast.AST, constants: dict[str, str]) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    msg = f"Unsupported allowlist element AST node: {type(node).__name__}"
    raise ValueError(msg)


def _extract_py_frozenset(source: str, name: str) -> set[str]:
    tree = ast.parse(source)
    constants: dict[str, str] = {}
    for stmt in tree.body:
        target_name: str | None = None
        value_node: ast.AST | None = None
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            target_name = stmt.target.id
            value_node = stmt.value
        elif (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
        ):
            target_name = stmt.targets[0].id
            value_node = stmt.value

        if target_name is None or value_node is None:
            continue

        if isinstance(value_node, ast.Constant) and isinstance(value_node.value, str):
            constants[target_name] = value_node.value
            continue

        if target_name == name:
            if (
                isinstance(value_node, ast.Call)
                and isinstance(value_node.func, ast.Name)
                and value_node.func.id in {"frozenset", "set"}
                and len(value_node.args) == 1
                and isinstance(value_node.args[0], (ast.Set, ast.List, ast.Tuple))
            ):
                return {_resolve_py_string(elt, constants) for elt in value_node.args[0].elts}
            if isinstance(value_node, (ast.Set, ast.List, ast.Tuple)):
                return {_resolve_py_string(elt, constants) for elt in value_node.elts}

    msg = f"Could not locate Python set '{name}'."
    raise ValueError(msg)


def _diff_sets(
    label: str,
    left: set[str],
    left_path: Path,
    right: set[str],
    right_path: Path,
) -> list[str]:
    errors: list[str] = []
    for item in sorted(left - right):
        errors.append(
            f"{label} drift: '{item}' present only in {left_path} (missing in {right_path})"
        )
    for item in sorted(right - left):
        errors.append(
            f"{label} drift: '{item}' present only in {right_path} (missing in {left_path})"
        )
    return errors


def check_allowlist_sync(root: Path) -> list[str]:
    """Compare TS and Python chat/embedding allowlists under root."""
    ts_path = root / TS_ALLOWLIST_REL
    api_path = root / API_SETTINGS_REL
    doc_path = root / DOC_CONFIG_REL

    ts_source = ts_path.read_text(encoding="utf-8")
    api_source = api_path.read_text(encoding="utf-8")
    doc_source = doc_path.read_text(encoding="utf-8")

    ts_chat = _extract_ts_const_array(ts_source, "ALLOWED_CHAT_MODELS")
    api_chat = _extract_py_frozenset(api_source, "ALLOWED_CHAT_MODELS")

    ts_emb = _extract_ts_const_array(ts_source, "ALLOWED_EMBEDDING_MODELS")
    doc_emb = _extract_py_frozenset(doc_source, "ALLOWED_EMBEDDING_MODELS")

    errors: list[str] = []
    errors.extend(
        _diff_sets("ALLOWED_CHAT_MODELS", ts_chat, TS_ALLOWLIST_REL, api_chat, API_SETTINGS_REL)
    )
    errors.extend(
        _diff_sets("ALLOWED_EMBEDDING_MODELS", ts_emb, TS_ALLOWLIST_REL, doc_emb, DOC_CONFIG_REL)
    )
    return errors


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Check TS/Python model allowlist synchronization.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory.",
    )
    args = parser.parse_args(argv)
    errors = check_allowlist_sync(args.root)
    if errors:
        for line in errors:
            sys.stderr.write(f"{line}\n")
        return 1
    sys.stdout.write("OK: TS and Python model allowlists are synchronized.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
