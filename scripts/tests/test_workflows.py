"""Structural checks for GitHub Actions workflows and Dependabot configuration."""
# ruff: noqa: S101, D103

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
DEPENDABOT_FILE = REPO_ROOT / ".github" / "dependabot.yml"
SHA_PIN_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _iter_uses(workflow_path: Path) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for line_no, raw_line in enumerate(workflow_path.read_text(encoding="utf-8").splitlines(), 1):
        match = re.match(r"^\s*-?\s*uses:\s*([^\s#]+)", raw_line)
        if match:
            found.append((line_no, match.group(1)))
    return found


def test_all_workflows_pin_actions_to_40_hex_sha_and_read_permissions() -> None:
    workflows = sorted(WORKFLOWS_DIR.glob("*.yml"))
    assert len(workflows) >= 4
    for wf in workflows:
        data = _load_yaml(wf)
        assert data.get("permissions") == {"contents": "read"}, f"{wf.name} default permissions"
        lines = wf.read_text(encoding="utf-8").splitlines()
        for line_no, ref in _iter_uses(wf):
            assert SHA_PIN_RE.match(ref), f"{wf.name}:{line_no} unpinned action: {ref}"
            assert "#" in lines[line_no - 1], f"{wf.name}:{line_no} missing version comment"


def test_ci_gate_covers_all_required_jobs_and_excludes_manual_tests() -> None:
    ci = _load_yaml(WORKFLOWS_DIR / "ci.yml")
    jobs = ci["jobs"]
    assert "ci-gate" in jobs
    gate = jobs["ci-gate"]
    assert gate.get("if") == "always()"

    required_jobs = {name for name in jobs if name != "ci-gate"}
    assert required_jobs == {
        "ts-checks",
        "py-api-checks",
        "py-doc-checks",
        "scripts-tests",
        "policy-and-contracts",
        "integration",
    }
    assert set(gate["needs"]) == required_jobs
    gate_script = gate["steps"][0]["run"]
    for job in required_jobs:
        # Anything but success, including skipped and cancelled, must fail the gate.
        assert f'"${{{{ needs.{job}.result }}}}" != "success"' in gate_script, job
    assert "exit 1" in gate_script
    integration_runs = [step.get("run") for step in jobs["integration"]["steps"]]
    assert "mise run test:integration" in integration_runs
    text = (WORKFLOWS_DIR / "ci.yml").read_text(encoding="utf-8")
    assert "test:manual" not in text
    assert "prerelease-lane" not in text
    assert "mise run test:ts" in text
    assert "check-allowlist-sync.py" in text


def test_mise_gate_runs_integration_tests_and_rejects_skips() -> None:
    tasks = tomllib.loads((REPO_ROOT / "mise.toml").read_text(encoding="utf-8"))["tasks"]
    assert set(tasks["gate"]["depends"]) == {
        "lint:ts",
        "lint:py",
        "test:ts",
        "test:py",
        "test:scripts",
        "guard:policy",
        "contracts:check",
        "test:integration",
    }
    for name in ("test:ts", "test:integration"):
        assert "node scripts/assert-no-skipped-tests.mjs" in tasks[name]["run"], name


def test_typescript_tests_enforce_branch_coverage() -> None:
    for app in ("web", "worker"):
        package = json.loads(
            (REPO_ROOT / "apps" / app / "package.json").read_text(encoding="utf-8")
        )
        # Vitest ignores the thresholds unless coverage is switched on.
        assert "--coverage" in package["scripts"]["test"], app
        # Browser tests need the whole stack running, so only the manual task may start them.
        assert not re.search(r"e2e|playwright", package["scripts"]["test"]), app
        config = (REPO_ROOT / "apps" / app / "vitest.config.ts").read_text(encoding="utf-8")
        assert re.search(r"thresholds:\s*\{\s*branches: 80,", config), app


def test_codeql_and_dependency_review_settings() -> None:
    codeql = _load_yaml(WORKFLOWS_DIR / "codeql.yml")
    langs = codeql["jobs"]["analyze"]["strategy"]["matrix"]["language"]
    assert langs == ["javascript-typescript", "python"]

    dep_review_text = (WORKFLOWS_DIR / "dependency-review.yml").read_text(encoding="utf-8")
    assert "fail-on-severity: high" in dep_review_text
    assert "deny-licenses:" in dep_review_text


@pytest.mark.parametrize(("failing_image", "exit_code"), [("pgvector", 1), ("", 0)])
def test_image_scan_covers_every_image_before_failing(
    tmp_path: Path, failing_image: str, exit_code: int
) -> None:
    sec = _load_yaml(WORKFLOWS_DIR / "security-daily.yml")
    steps = sec["jobs"]["trivy-fs-and-images"]["steps"]
    script = next(s["run"] for s in steps if s.get("name") == "Scan docker-compose images")
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/bash\n"
        'image="${@: -1}"\n'
        'echo "$image" >> "$SCANNED"\n'
        'if [ -n "$FAILING" ] && [[ "$image" == "$FAILING"* ]]; then exit 1; fi\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)
    scanned = tmp_path / "scanned.txt"
    # GitHub runs `shell: bash` steps with these flags.
    result = subprocess.run(  # noqa: S603 - runs the script from this repository's workflow
        ["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "SCANNED": str(scanned),
            "FAILING": failing_image,
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
        },
        check=False,
    )
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    images = {service["image"] for service in compose["services"].values()}
    assert set(scanned.read_text(encoding="utf-8").split()) == images
    assert result.returncode == exit_code


@pytest.mark.parametrize(
    ("step_name", "failing_command", "later_command"),
    [
        ("Audit JS/TS dependencies", "pnpm install", "pnpm audit"),
        ("Audit Python services/api dependencies", "uv sync", "uv audit"),
        ("Audit Python services/api dependencies", "uv audit", "pip-audit"),
        ("Audit Python services/doc dependencies", "uv sync", "uv audit"),
        ("Audit Python services/doc dependencies", "uv audit", "pip-audit"),
        ("Verify US/EU/JP origin & OCR policy", "forbid-model-ids.sh", "check-origin-policy.py"),
    ],
)
def test_audit_steps_run_every_check_before_failing(
    tmp_path: Path, step_name: str, failing_command: str, later_command: str
) -> None:
    sec = _load_yaml(WORKFLOWS_DIR / "security-daily.yml")
    steps = sec["jobs"]["sca-and-policy"]["steps"]
    script = next(s["run"] for s in steps if s.get("name") == step_name)
    for name in ("uv", "bash", "pnpm"):
        stub = tmp_path / name
        stub.write_text(
            "#!/bin/bash\n"
            'call="${0##*/} $*"\n'
            'echo "$call" >> "$CALLS"\n'
            'if [ -n "$FAILING" ] && [[ "$call" == *"$FAILING"* ]]; then exit 1; fi\n',
            encoding="utf-8",
        )
        stub.chmod(0o755)

    def run(failing: str) -> tuple[int, str]:
        calls = tmp_path / "calls.txt"
        calls.write_text("", encoding="utf-8")
        result = subprocess.run(  # noqa: S603 - runs the script from this repository's workflow
            ["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
            env={
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "CALLS": str(calls),
                "FAILING": failing,
                "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
            },
            check=False,
        )
        return result.returncode, calls.read_text(encoding="utf-8")

    exit_code, calls = run(failing_command)
    assert later_command in calls
    assert exit_code == 1
    assert run(later_command)[0] == 1
    assert run("")[0] == 0


def test_security_daily_and_prerelease_workflows() -> None:
    sec_text = (WORKFLOWS_DIR / "security-daily.yml").read_text(encoding="utf-8")
    sec = _load_yaml(WORKFLOWS_DIR / "security-daily.yml")
    on_block = sec.get("on") or sec.get(True)
    assert isinstance(on_block, dict)
    assert on_block["schedule"][0]["cron"] == "0 22 * * *"
    for required_tool in (
        "pnpm audit",
        "uv audit",
        "pip-audit",
        "trivy-action",
        "gitleaks-action",
        "zizmor-action",
        "cyclonedx",
        "GITHUB_STEP_SUMMARY",
    ):
        assert required_tool in sec_text

    assert "workflow_dispatch" in on_block
    # Without pipefail, `audit | tee` hides the audit's exit code.
    assert sec["defaults"]["run"]["shell"] == "bash"

    steps = [step for job in sec["jobs"].values() for step in job["steps"]]
    runs = "\n".join(step.get("run", "") for step in steps)
    assert "|| true" not in runs
    audits = [
        line
        for line in runs.splitlines()
        if re.search(r"pnpm audit|uv audit|pip-audit|trivy:\S+ image", line)
    ]
    assert len(audits) == 6
    for line in audits:
        assert 'tee -a "$GITHUB_STEP_SUMMARY"' in line, line

    fs_scan = next(s for s in steps if s.get("with", {}).get("severity") == "HIGH,CRITICAL")
    assert fs_scan["with"]["exit-code"] == "1"
    # The Trivy action only prints its table, so a later step must copy the report to the
    # summary, and it must run when the scan has failed the job.
    report = fs_scan["with"]["output"]
    publish = next(s for s in steps if f"cat {report}" in s.get("run", ""))
    assert steps.index(publish) == steps.index(fs_scan) + 1
    assert publish["if"] == "${{ !cancelled() }}"
    assert '>> "$GITHUB_STEP_SUMMARY"' in publish["run"]
    assert "image --severity HIGH,CRITICAL" in runs
    sbom = next(s for s in steps if s.get("with", {}).get("format") == "cyclonedx")
    upload = next(s for s in steps if "upload-artifact" in s.get("uses", ""))
    assert upload["with"]["path"] == sbom["with"]["output"]
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for service in compose["services"].values():
        assert service["image"] in runs, service["image"]

    # A finding in one scan must not skip the other scans or the SBOM.
    scan_steps = sec["jobs"]["trivy-fs-and-images"]["steps"]
    for step in scan_steps[scan_steps.index(fs_scan) + 1 :]:
        assert step.get("if") == "${{ !cancelled() }}", step["name"]

    sca_steps = sec["jobs"]["sca-and-policy"]["steps"]
    first_audit = next(i for i, s in enumerate(sca_steps) if "pnpm audit" in s.get("run", ""))
    assert len(sca_steps[first_audit + 1 :]) == 5
    for step in sca_steps[first_audit + 1 :]:
        assert step.get("if") == "${{ !cancelled() }}", step["name"]

    pre = _load_yaml(WORKFLOWS_DIR / "prerelease-lane.yml")
    pre_on = pre.get("on") or pre.get(True)
    assert isinstance(pre_on, dict)
    assert "schedule" in pre_on
    assert "workflow_dispatch" in pre_on
    job = pre["jobs"]["prerelease-checks"]
    # mise.toml and .python-version pin the stable runtimes, so the lane must override them.
    assert job["env"]["MISE_NODE_VERSION"].startswith("27")
    # Without this, mise ignores alpha builds and "27" fails to install until the stable release.
    assert job["env"]["MISE_PRERELEASES"] == "1"
    assert job["env"]["UV_PYTHON"] == "3.15"
    relax = next(s["run"] for s in job["steps"] if s.get("name", "").startswith("Relax"))
    for constraint in ("pkg.engines.node = ", "engineStrict: false", "requires-python = "):
        assert constraint in relax, constraint


def test_dependabot_ecosystems_cooldowns_and_ts6_ignore() -> None:
    dep = _load_yaml(DEPENDABOT_FILE)
    updates = dep["updates"]
    ecosystems = {entry["package-ecosystem"] for entry in updates}
    assert {"npm", "uv", "docker", "docker-compose", "github-actions"}.issubset(ecosystems)
    for entry in updates:
        assert entry["schedule"]["interval"] == "weekly"
        assert "cooldown" in entry

    schemas_entry = next(
        e
        for e in updates
        if e["package-ecosystem"] == "npm" and e["directory"] == "/packages/schemas"
    )
    ignores = schemas_entry["ignore"]
    assert any(
        item["dependency-name"] == "typescript"
        and "version-update:semver-major" in item.get("update-types", [])
        for item in ignores
    )


def test_image_findings_are_reported_without_failing_the_job(tmp_path: Path) -> None:
    """Third-party dev images are report-only; our own dependencies still fail the job."""
    sec = _load_yaml(WORKFLOWS_DIR / "security-daily.yml")
    steps = sec["jobs"]["trivy-fs-and-images"]["steps"]
    script = next(s["run"] for s in steps if s.get("name") == "Scan docker-compose images")
    docker = tmp_path / "docker"
    # Stands in for a scan that finds something: exits with whatever --exit-code asks for.
    docker.write_text(
        "#!/bin/bash\n"
        "echo finding\n"
        'while [ $# -gt 0 ]; do [ "$1" = --exit-code ] && exit "$2"; shift; done\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)
    summary = tmp_path / "summary.md"
    result = subprocess.run(  # noqa: S603 - runs the script from this repository's workflow
        ["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_STEP_SUMMARY": str(summary)},
        check=False,
    )
    assert result.returncode == 0
    assert "finding" in summary.read_text(encoding="utf-8")

    filesystem = next(
        s for s in steps if s.get("name") == "Run Trivy filesystem vulnerability scanner"
    )
    assert filesystem["with"]["exit-code"] == "1"


def test_gitleaks_ignores_only_single_reviewed_findings() -> None:
    """Each entry names one line of one commit, so a new secret is still reported."""
    lines = (REPO_ROOT / ".gitleaksignore").read_text(encoding="utf-8").splitlines()
    entries = [line for line in lines if line and not line.startswith("#")]
    assert entries
    for entry in entries:
        assert re.fullmatch(r"[0-9a-f]{64}:[^:*]+:[a-z0-9-]+:[0-9]+", entry), entry
