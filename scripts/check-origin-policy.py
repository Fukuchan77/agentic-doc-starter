#!/usr/bin/env python3
"""Verify US/EU/JP origin policy for models, OCR engines, and lockfiles."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

DEFAULT_ROOT = Path(__file__).resolve().parents[1]

PROHIBITED_MODEL_TOKENS: tuple[str, ...] = (
    "qwen",
    "deepseek",
    "chatglm",
    "glm-",
    "bge-",
    "baai/",
    "kimi",
    "moonshot",
    "minimax",
    "yi-",
    "internlm",
    "baichuan",
    "yandex",
    "gigachat",
    "kandinsky",
)

PROHIBITED_LOCK_PACKAGES: tuple[str, ...] = (
    "rapidocr",
    "rapidocr-onnxruntime",
    "paddleocr",
    "paddlepaddle",
)

MODEL_CONFIG_REL_PATHS: tuple[str, ...] = (
    ".env.example",
    "docker-compose.yml",
    "mise.toml",
    "scripts/mlx-serve.sh",
    "packages/config/src/model-allowlist.ts",
    "services/api/app/config/settings.py",
    "services/doc/app/config.py",
)

# Relative paths explicitly excluded from checks, mapped to the documented reason.
# Keep empty unless a reviewed exception is recorded with a non-empty reason.
EXCLUDED_PATHS: dict[str, str] = {}

_LOCK_PACKAGE_NAME_RE = re.compile(r'^\s*name\s*=\s*"([^"]+)"', re.MULTILINE)

_OCR_AUTO_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\bOcrAutoOptions\b"),
        "OcrAutoOptions is prohibited; pin Tesseract or OcrMac.",
    ),
    (
        re.compile(r"""\bkind\s*=\s*["']auto["']"""),
        "OCR kind='auto' is prohibited; pin Tesseract or OcrMac.",
    ),
    (
        re.compile(r"\bocr_options\s*=\s*None\b"),
        "ocr_options=None enables auto OCR selection; pin Tesseract or OcrMac.",
    ),
)


def validate_exclusions(excluded_paths: Mapping[str, str]) -> list[str]:
    """Ensure every configured exclusion documents a non-empty reason."""
    violations: list[str] = []
    for rel_path, reason in excluded_paths.items():
        if not reason.strip():
            violations.append(f"exclusion '{rel_path}' is missing a documented reason")
    return violations


def check_scan_targets(root: Path) -> list[str]:
    """Fail when a scan target is gone, so a rename cannot silently disable a check."""
    violations = [
        f"{rel_str}: expected file is missing; update MODEL_CONFIG_REL_PATHS if it moved"
        for rel_str in MODEL_CONFIG_REL_PATHS
        if not (root / rel_str).is_file()
    ]
    if not any(root.glob("services/*/uv.lock")):
        violations.append("services/*/uv.lock: no lockfile found to check")
    if not any(root.glob("services/doc/app/**/*.py")):
        violations.append("services/doc/app: no Python file found to check")
    return violations


def check_model_configs(root: Path) -> list[str]:
    """Scan model allowlists, env templates, and runtime configs for prohibited tokens."""
    violations: list[str] = []
    for rel_str in MODEL_CONFIG_REL_PATHS:
        if rel_str in EXCLUDED_PATHS:
            continue
        path = root / rel_str
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            lowered = line.lower()
            if lowered.lstrip().startswith(("#", "//", "*")):
                continue
            for token in PROHIBITED_MODEL_TOKENS:
                if token in lowered:
                    violations.append(f"{rel_str}:{line_no}: prohibited model token '{token}'")
    return violations


def check_lockfiles(root: Path) -> list[str]:
    """Ensure prohibited OCR packages never appear in any services/*/uv.lock."""
    violations: list[str] = []
    services_dir = root / "services"
    if not services_dir.exists():
        return violations
    for lock_path in sorted(services_dir.glob("*/uv.lock")):
        rel_str = lock_path.relative_to(root).as_posix()
        if rel_str in EXCLUDED_PATHS:
            continue
        content = lock_path.read_text(encoding="utf-8")
        found = {match.group(1).lower() for match in _LOCK_PACKAGE_NAME_RE.finditer(content)}
        for pkg in PROHIBITED_LOCK_PACKAGES:
            if pkg in found:
                violations.append(f"{rel_str}: prohibited package '{pkg}' present in lockfile")
    return violations


def _scan_docling_file(py_file: Path, rel_str: str) -> list[str]:
    """Scan a single Python file under services/doc/app for OCR auto-selection."""
    violations: list[str] = []
    text = py_file.read_text(encoding="utf-8")
    for line_no, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        for pattern, message in _OCR_AUTO_PATTERNS:
            if pattern.search(line):
                violations.append(f"{rel_str}:{line_no}: {message}")
    return violations


def check_docling_ocr_pinning(root: Path) -> list[str]:
    """Ensure services/doc never uses Docling OCR auto-selection."""
    violations: list[str] = []
    doc_app = root / "services/doc/app"
    if not doc_app.exists():
        return violations
    for py_file in sorted(doc_app.rglob("*.py")):
        rel_str = py_file.relative_to(root).as_posix()
        if rel_str in EXCLUDED_PATHS:
            continue
        violations.extend(_scan_docling_file(py_file, rel_str))
    return violations


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the origin policy checker."""
    parser = argparse.ArgumentParser(
        description="Verify US/EU/JP origin policy for models, OCR engines, and lockfiles.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=DEFAULT_ROOT,
        help="Repository root directory to inspect (defaults to this repository).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run all origin and OCR policy checks."""
    args = parse_args(argv)
    root = args.root.resolve()
    violations = [
        *validate_exclusions(EXCLUDED_PATHS),
        *check_scan_targets(root),
        *check_model_configs(root),
        *check_lockfiles(root),
        *check_docling_ocr_pinning(root),
    ]
    if violations:
        sys.stderr.write("ERROR [origin-policy]: Policy violations detected:\n")
        for item in violations:
            sys.stderr.write(f"  - {item}\n")
        return 1

    sys.stdout.write("OK [origin-policy]: US/EU/JP model & OCR policy checks passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
