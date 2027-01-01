"""Validate required repository documentation, ADRs, security docs, and zero spec pointers."""
# ruff: noqa: S101, S603, D103

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_REF_RE = re.compile(r"(specs/|REQ-\d+|DES-[A-Z0-9]+|\bT-\d+|Requirement\s+\d+\.\d+)")
ADR_REF_RE = re.compile(r"ADR-(\d{4})")
ADR_COUNT = 10
ADR_HEADINGS = ("## 判断", "## 理由", "## 見直し条件")
THREATS = (
    "なりすまし承認",
    "承認トークン再利用",
    "台帳改ざん",
    "プロンプト注入",
    "悪意あるアップロード",
    "テナント越境",
)
THREAT_FIELDS = ("**資産**", "**攻撃**", "**対策**", "**残存リスク**")

REQUIRED_TERMS: dict[str, tuple[str, ...]] = {
    "README.md": (
        "cp .env.example .env",
        "mise run setup",
        "mise run dev:infra",
        "mise run gate",
        "contracts:gen",
        "test:manual:",
        "Linux / WSL2",
        "LLM_PROFILE_FAST",
        "LLM_PROFILE_REASONING",
        "docs/known-limitations.md",
    ),
    "CONTRIBUTING.md": (
        "merge commit",
        ".gitleaks.toml",
        "mise run gate",
        "CI Gate",
        "gh api repos/{owner}/{repo}/branches/main/protection",
    ),
    "AGENTS.md": (
        "mise run gate",
        "--no-cov",
        "packages/service-clients",
        "test:integration",
        "test:manual:",
    ),
    ".sdd/steering/tech.md": ("**Gate command**: `mise run gate`", "Inngest v4", "@inngest/test"),
    ".sdd/memory/constitution.md": ("origin", "strict", "decimal", "test"),
    ".sdd/security/reviewed-decisions.md": (
        "人の確認",
        "承認トークン表示",
        "Document Service の認可なし",
        "スタブ認証",
        "申告値",
        "SSPL-1.0",
        "MLX",
        "仕様逸脱",
        "CVE-2026-137940",
    ),
    ".sdd/security/threat-model.md": ("Taint/PII ガードは未対応",),
    "docs/known-limitations.md": (
        "非永続化",
        "再利用",
        "スタブ認証",
        "DOCX",
        "XLSX",
        "申告値",
        "最大 1 時間",
        "Ollama",
        "MLX",
        "Blob",
    ),
    "docs/macos-mlx.md": ("mise run mlx:serve", "Apple Silicon", "排他", "メモリの目安"),
    "docs/enterprise-migration.md": (
        "業務ドメイン",
        "決定論ルール",
        "認証",
        "AI ゲートウェイ",
        "評価データ",
        "Taint/PII ガード",
    ),
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _check_adrs(root: Path) -> list[str]:
    errors: list[str] = []
    for idx in range(1, ADR_COUNT + 1):
        matches = list((root / "docs" / "adr").glob(f"{idx:04d}-*.md"))
        if len(matches) != 1:
            errors.append(f"Missing ADR {idx:04d}")
            continue
        lines = _read(matches[0]).splitlines()
        errors.extend(f"ADR {idx:04d} missing '{h}'" for h in ADR_HEADINGS if h not in lines)
    return errors


def _check_threats(root: Path) -> list[str]:
    errors: list[str] = []
    sections = _read(root / ".sdd/security/threat-model.md").split("\n## ")[1:]
    for threat in THREATS:
        section = next((s for s in sections if threat in s.splitlines()[0]), None)
        if section is None:
            errors.append(f"threat-model.md missing '{threat}'")
            continue
        errors.extend(f"'{threat}' missing '{f}'" for f in THREAT_FIELDS if f not in section)
    return errors


def check_docs(root: Path) -> list[str]:
    """Return a list of missing documentation items or content issues under root."""
    errors = _check_adrs(root) + _check_threats(root)
    for rel, terms in REQUIRED_TERMS.items():
        if not (root / rel).is_file():
            errors.append(f"Missing {rel}")
            continue
        text = _read(root / rel).lower()
        errors.extend(f"{rel} missing '{term}'" for term in terms if term.lower() not in text)
    return errors


def _write_sample(root: Path) -> None:
    """Write the smallest documentation set that satisfies every check."""
    for rel, terms in REQUIRED_TERMS.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(terms) + "\n", encoding="utf-8")
    fields = "\n".join(THREAT_FIELDS)
    with (root / ".sdd/security/threat-model.md").open("a", encoding="utf-8") as handle:
        handle.writelines(f"\n## {threat}\n{fields}\n" for threat in THREATS)
    adr_dir = root / "docs" / "adr"
    adr_dir.mkdir(parents=True)
    for idx in range(1, ADR_COUNT + 1):
        (adr_dir / f"{idx:04d}-x.md").write_text("\n".join(ADR_HEADINGS), encoding="utf-8")


def _drop(path: Path, text: str) -> None:
    content = path.read_text(encoding="utf-8")
    assert text in content
    path.write_text(content.replace(text, ""), encoding="utf-8")


def test_complete_sample_passes(tmp_path: Path) -> None:
    _write_sample(tmp_path)
    assert check_docs(tmp_path) == []


@pytest.mark.parametrize(
    ("rel", "term"), [(rel, term) for rel, terms in REQUIRED_TERMS.items() for term in terms]
)
def test_missing_term_is_named(tmp_path: Path, rel: str, term: str) -> None:
    _write_sample(tmp_path)
    _drop(tmp_path / rel, term)
    assert f"{rel} missing '{term}'" in check_docs(tmp_path)


@pytest.mark.parametrize("rel", list(REQUIRED_TERMS))
def test_missing_file_is_named(tmp_path: Path, rel: str) -> None:
    _write_sample(tmp_path)
    (tmp_path / rel).unlink()
    assert f"Missing {rel}" in check_docs(tmp_path)


def test_missing_adr_heading_and_threat_parts_are_named(tmp_path: Path) -> None:
    _write_sample(tmp_path)
    (tmp_path / "docs/adr/0003-x.md").unlink()
    _drop(tmp_path / "docs/adr/0005-x.md", "## 見直し条件")
    threat_model = tmp_path / ".sdd/security/threat-model.md"
    _drop(threat_model, "## テナント越境")
    text = threat_model.read_text(encoding="utf-8")
    threat_model.write_text(text.replace("**残存リスク**", "", 1), encoding="utf-8")
    assert set(check_docs(tmp_path)) == {
        "Missing ADR 0003",
        "ADR 0005 missing '## 見直し条件'",
        "threat-model.md missing 'テナント越境'",
        "'なりすまし承認' missing '**残存リスク**'",
    }


def test_real_repository_docs_complete() -> None:
    assert check_docs(REPO_ROOT) == []


def _repository_files() -> list[str]:
    """Tracked files plus new files that are not ignored."""
    git_bin = shutil.which("git")
    assert git_bin is not None
    result = subprocess.run(
        [git_bin, "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [
        rel
        for rel in result.stdout.splitlines()
        if (REPO_ROOT / rel).is_file()
        and Path(rel).suffix not in {".png", ".jpg", ".pdf", ".lock"}
        and not rel.startswith(("specs/", ".sdd/"))
        and rel not in {"AGENTS.md", "scripts/tests/test_docs.py"}
    ]


def test_no_spec_references_in_code_and_docs() -> None:
    offenders = [
        rel
        for rel in _repository_files()
        if SPEC_REF_RE.search((REPO_ROOT / rel).read_text(encoding="utf-8", errors="ignore"))
    ]
    assert offenders == [], f"Found spec references in: {offenders}"


def test_adr_references_point_to_existing_files() -> None:
    referenced = {
        number
        for rel in _repository_files()
        for number in ADR_REF_RE.findall(
            (REPO_ROOT / rel).read_text(encoding="utf-8", errors="ignore")
        )
    }
    assert {"0005", "0009"} <= referenced
    existing = {path.name[:4] for path in (REPO_ROOT / "docs" / "adr").glob("*.md")}
    assert referenced <= existing
