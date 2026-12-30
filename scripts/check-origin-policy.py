#!/usr/bin/env python3
"""Verify US/EU/JP origin policy for models, OCR engines, and lockfiles."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PROHIBITED_MODEL_TOKENS = (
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

PROHIBITED_LOCK_PACKAGES = (
    "rapidocr",
    "rapidocr-onnxruntime",
    "paddleocr",
    "paddlepaddle",
)

MODEL_CONFIG_FILES = [
    ROOT / ".env.example",
    ROOT / "packages/config/src/model-allowlist.ts",
    ROOT / "services/api/app/config/settings.py",
    ROOT / "services/doc/app/config.py",
]

LOCKFILES = [
    ROOT / "services/api/uv.lock",
    ROOT / "services/doc/uv.lock",
]


def check_model_configs() -> list[str]:
    """Scan model allowlists and env templates for prohibited origin tokens."""
    violations: list[str] = []
    for path in MODEL_CONFIG_FILES:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            lowered = line.lower()
            if lowered.lstrip().startswith(("#", "//", "*")):
                continue
            for token in PROHIBITED_MODEL_TOKENS:
                if token in lowered:
                    rel = path.relative_to(ROOT)
                    violations.append(f"{rel}:{line_no}: prohibited model token '{token}'")
    return violations


def check_lockfiles() -> list[str]:
    """Ensure prohibited OCR packages never appear in uv.lock."""
    violations: list[str] = []
    pattern = re.compile(r'^name\s*=\s*"([^"]+)"', re.MULTILINE)
    for lock_path in LOCKFILES:
        if not lock_path.exists():
            continue
        content = lock_path.read_text(encoding="utf-8")
        found = {match.group(1).lower() for match in pattern.finditer(content)}
        for pkg in PROHIBITED_LOCK_PACKAGES:
            if pkg in found:
                rel = lock_path.relative_to(ROOT)
                violations.append(f"{rel}: prohibited package '{pkg}' present in lockfile")
    return violations


def check_docling_ocr_pinning() -> list[str]:
    """Ensure services/doc never uses Docling OcrAutoOptions."""
    violations: list[str] = []
    doc_app = ROOT / "services/doc/app"
    if not doc_app.exists():
        return violations
    for py_file in doc_app.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        if "OcrAutoOptions" in text:
            rel = py_file.relative_to(ROOT)
            violations.append(f"{rel}: OcrAutoOptions is prohibited; pin Tesseract or OcrMac.")
    return violations


def main() -> int:
    """Run all origin and OCR policy checks."""
    violations = [
        *check_model_configs(),
        *check_lockfiles(),
        *check_docling_ocr_pinning(),
    ]
    if violations:
        print("ERROR [origin-policy]: Policy violations detected:", file=sys.stderr)
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("OK [origin-policy]: US/EU/JP model & OCR policy checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
