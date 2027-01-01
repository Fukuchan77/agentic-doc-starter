"""Measure latency, peak memory, and parse-to-approval time of the running local stack.

Run it through `mise run test:manual:nfr`. Exit codes: 0 = PASS, 1 = FAIL, 3 = NOT_RUN.
"""

from __future__ import annotations

import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]

P95_LATENCY_LIMIT_MS = 200.0
PEAK_MEMORY_LIMIT_GB = 15.5
END_TO_END_LIMIT_SECONDS = 180.0
# Non-ASCII characters count as one token each, so this always exceeds the local context
# budget and the analysis returns without calling the model.
NON_ASCII_SKIP_LLM_TEXT_LEN = 20_000

WARMUP_CALLS = 20
MEASURED_CALLS = 200
MEMORY_SAMPLE_INTERVAL_SECONDS = 1.0
POLL_INTERVAL_SECONDS = 0.5
PS_COLUMNS = 4
TOP_ROW = re.compile(r"\s*(\d+)\s+(\d+)([BKMG])[+-]?\s*")
TOP_UNIT_KIB = {"B": 1 / 1024, "K": 1.0, "M": 1024.0, "G": 1024.0**2}
EXIT_PASS, EXIT_FAIL, EXIT_NOT_RUN = 0, 1, 3

LATENCY_ENDPOINTS = (
    "register",
    "dispatched",
    "get_job",
    "status",
    "pending",
    "decide",
    "ledger",
    "commit",
)
STACK_PROCESS_PATTERNS = ("mise run dev:", "mise run mlx:", "ollama", "mlx_lm", "vllm-mlx")
CONTAINER_PROCESS_PATTERNS = ("containerd-shim",)
# A job with one of these checks reached approval without a model analysis.
NOT_ANALYZED_CODES = frozenset({"LLM_ANALYSIS_FAILED", "DOCUMENT_EXCEEDS_CONTEXT"})
TERMINAL_STATUSES = frozenset({"completed", "rejected", "expired", "failed"})


class MeasurementError(RuntimeError):
    """The stack answered in a way that makes the measurement invalid."""


def nearest_rank_p95(samples_ms: Sequence[float]) -> float:
    """Compute the 95th percentile using the deterministic nearest-rank method."""
    if not samples_ms:
        msg = "Cannot compute p95 of an empty sample sequence"
        raise ValueError(msg)
    ordered = sorted(samples_ms)
    rank = math.ceil(0.95 * len(ordered))
    index = max(0, min(len(ordered) - 1, rank - 1))
    return float(ordered[index])


def evaluate_latency_p95(
    samples_ms: Sequence[float], limit_ms: float = P95_LATENCY_LIMIT_MS
) -> tuple[bool, float]:
    """Return (passed, p95_ms) for API response latency samples."""
    p95 = nearest_rank_p95(samples_ms)
    return (p95 <= limit_ms, p95)


def evaluate_peak_memory_gb(
    host_gb_samples: Sequence[float],
    container_gb_samples: Sequence[float],
    limit_gb: float = PEAK_MEMORY_LIMIT_GB,
) -> tuple[bool, float]:
    """Sum paired host and container memory samples and evaluate peak against limit_gb."""
    if len(host_gb_samples) != len(container_gb_samples):
        msg = "Host and container sample sequences must have equal length"
        raise ValueError(msg)
    if not host_gb_samples:
        msg = "Cannot evaluate peak memory of empty samples"
        raise ValueError(msg)
    totals = [h + c for h, c in zip(host_gb_samples, container_gb_samples, strict=True)]
    peak = max(totals)
    return (peak <= limit_gb, peak)


def evaluate_end_to_end_seconds(
    elapsed_seconds: float,
    limit_seconds: float = END_TO_END_LIMIT_SECONDS,
) -> bool:
    """Return True when parse-to-awaiting_approval completes within limit_seconds."""
    return elapsed_seconds <= limit_seconds


def _parse_ps_rows(ps_output: str) -> dict[int, tuple[int, float, str]]:
    """Parse `ps -axo pid=,ppid=,rss=,args=` into {pid: (ppid, rss_kib, args)}."""
    rows: dict[int, tuple[int, float, str]] = {}
    for line in ps_output.splitlines():
        parts = line.split(None, 3)
        if len(parts) == PS_COLUMNS and all(part.isdigit() for part in parts[:3]):
            rows[int(parts[0])] = (int(parts[1]), float(parts[2]), parts[3])
    return rows


def _with_descendants(rows: dict[int, tuple[int, float, str]], roots: set[int]) -> set[int]:
    selected = set(roots)
    while True:
        children = {pid for pid, (ppid, _, _) in rows.items() if ppid in selected} - selected
        if not children:
            return selected
        selected |= children


def parse_top_footprint_kib(top_output: str) -> dict[int, float]:
    """Parse macOS `top -l 1 -stats pid,mem` into {pid: physical footprint in KiB}."""
    matches = (TOP_ROW.fullmatch(line) for line in top_output.splitlines())
    footprints = {int(m[1]): int(m[2]) * TOP_UNIT_KIB[m[3]] for m in matches if m}
    if not footprints:
        msg = "No process rows in top output"
        raise ValueError(msg)
    return footprints


def sum_stack_memory_kib(
    ps_output: str,
    footprints_kib: Mapping[int, float] | None = None,
    include: Sequence[str] = STACK_PROCESS_PATTERNS,
    exclude: Sequence[str] = CONTAINER_PROCESS_PATTERNS,
) -> float:
    """Sum the memory (KiB) of the local stack and its child processes.

    A process counts with its footprint when one is given, otherwise with its RSS. On
    macOS the RSS leaves out GPU memory, which is where MLX keeps the model weights.
    On Linux, container processes also show up in `ps`. They are counted from
    `docker stats`, so everything below a container shim is left out here.
    """
    rows = _parse_ps_rows(ps_output)

    def matching(patterns: Sequence[str]) -> set[int]:
        return {pid for pid, row in rows.items() if any(p in row[2] for p in patterns)}

    selected = _with_descendants(rows, matching(include))
    selected -= _with_descendants(rows, matching(exclude))
    footprints = footprints_kib or {}
    return sum(footprints.get(pid, rows[pid][1]) for pid in selected)


def parse_docker_stats_mib(stats_output: str) -> float:
    """Sum memory usage (MiB) from `docker stats --no-stream --format '{{.MemUsage}}'` output."""
    total_mib = 0.0
    for line in stats_output.splitlines():
        first = line.split("/", 1)[0].strip()
        if not first:
            continue
        if first.endswith("GiB"):
            total_mib += float(first[:-3].strip()) * 1024.0
        elif first.endswith("MiB"):
            total_mib += float(first[:-3].strip())
        elif first.endswith("KiB"):
            total_mib += float(first[:-3].strip()) / 1024.0
        else:
            msg = f"Unexpected memory unit in docker stats output: {first}"
            raise ValueError(msg)
    return total_mib


@dataclass
class LatencyRun:
    """Walk jobs through the Agent API one at a time and time the eight measured calls."""

    client: httpx.Client
    tenant_id: str
    warmup: int = WARMUP_CALLS
    measured: int = MEASURED_CALLS
    timings: dict[str, list[float]] = field(
        default_factory=lambda: {name: [] for name in LATENCY_ENDPOINTS}
    )

    def run(self) -> dict[str, list[float]]:
        """Return the measured samples (ms) per endpoint, without the warm-up calls."""
        for _ in range(self.warmup + self.measured):
            self._walk_one_job()
        return {name: samples[self.warmup :] for name, samples in self.timings.items()}

    def _call(
        self,
        method: str,
        path: str,
        role: str,
        *,
        name: str | None = None,
        body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        headers = {
            "X-Dev-Tenant-Id": self.tenant_id,
            "X-Dev-Actor-Id": f"nfr-{role}",
            "X-Dev-Roles": role,
            **(extra_headers or {}),
        }
        started = time.perf_counter()
        response = self.client.request(method, f"/api/v1{path}", headers=headers, json=body)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if not response.is_success:
            msg = f"{method} {path} returned {response.status_code}"
            raise MeasurementError(msg)
        if name is not None:
            self.timings[name].append(elapsed_ms)
        return response.json() if response.content else None

    def _walk_one_job(self) -> None:
        job_id = str(uuid4())
        amounts = {"subtotal_amount": "100000", "tax_amount": "10000", "total_amount": "110000"}
        job = {"job_id": job_id, "tenant_id": self.tenant_id}
        self._call(
            "POST",
            "/jobs",
            "requester",
            name="register",
            body={
                **job,
                **amounts,
                "document_sha256": "0" * 64,
                "document_blob_uri": f"blob://documents/{self.tenant_id}/{job_id}/document.pdf",
            },
            extra_headers={"Idempotency-Key": job_id},
        )
        self._call("POST", f"/jobs/{job_id}/dispatched", "requester", name="dispatched")
        self._call("GET", f"/jobs/{job_id}", "requester", name="get_job")
        for status in ("parsing", "analyzing"):
            self._call("POST", f"/jobs/{job_id}/status", "workflow", body={"status": status})
        self._analyze_without_model({**job, **amounts})
        self._call(
            "POST",
            f"/jobs/{job_id}/status",
            "workflow",
            name="status",
            body={"status": "awaiting_approval"},
        )
        pending = self._call("GET", "/approvals/pending", "approver", name="pending")
        token = next(item["approval_token"] for item in pending if item["job_id"] == job_id)
        self._call(
            "POST",
            "/approvals/decide",
            "approver",
            name="decide",
            body={**job, "decision": "approved", "approval_token": token},
        )
        self._call("GET", f"/jobs/{job_id}/ledger", "approver", name="ledger")
        self._call("POST", f"/jobs/{job_id}/commit", "workflow", name="commit")

    def _analyze_without_model(self, fields: dict[str, Any]) -> None:
        evidence = {"page_number": 1, "x0": 0.1, "y0": 0.1, "x1": 0.5, "y1": 0.2, "snippet": "x"}
        proposal = self._call(
            "POST",
            "/proposals/analyze",
            "workflow",
            body={
                **fields,
                "document_text": "証" * NON_ASCII_SKIP_LLM_TEXT_LEN,
                "evidence_refs": [evidence],
            },
        )
        codes = {check["rule_code"] for check in proposal["deterministic_checks"]}
        if "DOCUMENT_EXCEEDS_CONTEXT" not in codes:
            msg = "The analysis called the model instead of stopping at the context budget"
            raise MeasurementError(msg)


def _run_command(name: str, *args: str) -> str:
    executable = shutil.which(name)
    if executable is None:
        msg = f"Command not found: {name}"
        raise MeasurementError(msg)
    completed = subprocess.run(  # noqa: S603 - fixed commands defined in this file
        [executable, *args], capture_output=True, text=True, check=True
    )
    return completed.stdout


@dataclass
class MemorySampler:
    """Sample host and container memory in the background until stopped."""

    host_gb: list[float] = field(default_factory=list[float])
    container_gb: list[float] = field(default_factory=list[float])
    error: Exception | None = None
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    def __enter__(self) -> MemorySampler:
        """Start sampling."""
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Stop sampling and wait for the last sample."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    def _loop(self) -> None:
        try:
            on_macos = platform.system() == "Darwin"
            with ThreadPoolExecutor(max_workers=3) as pool:
                while True:
                    started = time.monotonic()
                    ps = pool.submit(_run_command, "ps", "-axo", "pid=,ppid=,rss=,args=")
                    top = (
                        pool.submit(_run_command, "top", "-l", "1", "-stats", "pid,mem")
                        if on_macos
                        else None
                    )
                    stats = pool.submit(
                        _run_command, "docker", "stats", "--no-stream", "--format", "{{.MemUsage}}"
                    )
                    footprints = parse_top_footprint_kib(top.result()) if top else None
                    host = sum_stack_memory_kib(ps.result(), footprints) * 1024 / 1e9
                    container = parse_docker_stats_mib(stats.result()) * 1024**2 / 1e9
                    self.host_gb.append(host)
                    self.container_gb.append(container)
                    remaining = MEMORY_SAMPLE_INTERVAL_SECONDS - (time.monotonic() - started)
                    if self._stop.wait(max(0.0, remaining)):
                        return
        except (MeasurementError, OSError, ValueError, subprocess.CalledProcessError) as exc:
            self.error = exc


def make_sample_pdf() -> bytes:
    """Build the three-page synthetic invoice with the integration tests' generator."""
    generator = REPO_ROOT / "apps/worker/tests/integration/fixtures/make-pdf.ts"
    script = (
        f"import {{ makePdf }} from {json.dumps(generator.as_uri())};"
        'process.stdout.write(makePdf({ pages: 3, text: "Invoice total 110000" }));'
    )
    node = shutil.which("node")
    if node is None:
        msg = "Command not found: node"
        raise MeasurementError(msg)
    completed = subprocess.run(  # noqa: S603 - fixed script defined above
        [node, "--input-type=module", "-e", script], capture_output=True, check=True
    )
    return completed.stdout


def run_one_job(
    client: httpx.Client, tenant_id: str, pdf: bytes, timeout_seconds: float
) -> tuple[str, float, str]:
    """Submit one PDF through the web app; return the last status, elapsed seconds and job id.

    The clock starts at submission, so the result also includes the queueing before the parse.
    """
    identity = {"tenantId": tenant_id, "actorId": "nfr-requester", "roles": ["requester"]}
    client.post("/api/dev/identity", json=identity).raise_for_status()
    started = time.monotonic()
    submitted = client.post(
        "/api/jobs",
        files={"file": ("invoice.pdf", pdf, "application/pdf")},
        data={"subtotalAmount": "100000", "taxAmount": "10000", "totalAmount": "110000"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    submitted.raise_for_status()
    job_id = submitted.json()["jobId"]
    while True:
        status = str(client.get(f"/api/jobs/{job_id}").raise_for_status().json()["status"])
        elapsed = time.monotonic() - started
        done = status == "awaiting_approval" or status in TERMINAL_STATUSES
        if done or elapsed > timeout_seconds:
            return status, elapsed, job_id
        time.sleep(POLL_INTERVAL_SECONDS)


def check_analysis(client: httpx.Client, tenant_id: str, job_id: str) -> tuple[bool, str]:
    """Check that the model analysed the job, as an approver sees it.

    A failed analysis is routed to manual review and still waits for approval, so the job
    status alone does not show it.
    """
    identity = {"tenantId": tenant_id, "actorId": "nfr-approver", "roles": ["approver"]}
    client.post("/api/dev/identity", json=identity).raise_for_status()
    pending = client.get("/api/approvals").raise_for_status().json()
    item = next((item for item in pending if item["jobId"] == job_id), None)
    if item is None:
        msg = "The job is not in the pending approvals"
        raise MeasurementError(msg)
    codes = {check["rule_code"] for check in item["proposal"]["deterministic_checks"]}
    failed = sorted(codes & NOT_ANALYZED_CODES)
    if failed:
        return (False, f"analysis: not done ({', '.join(failed)})")
    return (True, "analysis: done by the model")


def _verdict(*, passed: bool) -> str:
    return "PASS" if passed else "FAIL"


def _measure_latency(api_url: str, tenant_id: str) -> list[tuple[bool, str]]:
    with httpx.Client(base_url=api_url, timeout=60.0) as client:
        samples = LatencyRun(client, tenant_id).run()
    results: list[tuple[bool, str]] = []
    for name in LATENCY_ENDPOINTS:
        passed, p95 = evaluate_latency_p95(samples[name])
        text = f"latency {name}: p95 {p95:.3f} ms (limit {P95_LATENCY_LIMIT_MS} ms)"
        results.append((passed, text))
    return results


def _measure_job(web_url: str, tenant_id: str) -> list[tuple[bool, str]]:
    pdf = make_sample_pdf()
    with httpx.Client(base_url=web_url, timeout=60.0) as client, MemorySampler() as sampler:
        status, elapsed, job_id = run_one_job(client, tenant_id, pdf, END_TO_END_LIMIT_SECONDS)
        analysis = (
            [check_analysis(client, tenant_id, job_id)] if status == "awaiting_approval" else []
        )
    if sampler.error is not None:
        msg = f"Memory sampling failed: {sampler.error}"
        raise MeasurementError(msg)
    in_time = status == "awaiting_approval" and evaluate_end_to_end_seconds(elapsed)
    fits, peak = evaluate_peak_memory_gb(sampler.host_gb, sampler.container_gb)
    return [
        (in_time, f"end-to-end: {status} after {elapsed:.1f} s (limit {END_TO_END_LIMIT_SECONDS})"),
        (
            fits,
            f"peak memory: {peak:.2f} GB over {len(sampler.host_gb)} samples "
            f"(limit {PEAK_MEMORY_LIMIT_GB} GB)",
        ),
        *analysis,
    ]


def main() -> int:
    """Run every measurement and print one PASS or FAIL line per threshold."""
    tenant_id = f"tenant-nfr-{int(time.time())}"
    api_url = os.environ.get("AGENT_API_BASE_URL", "http://127.0.0.1:8000")
    web_url = os.environ.get("WEB_BASE_URL", "http://127.0.0.1:3000")
    ram_profile = os.environ.get("LOCAL_RAM_PROFILE", "16gb")
    write = sys.stdout.write
    write(
        f"tenant={tenant_id} ram_profile={ram_profile} concurrency=1 "
        f"warmup={WARMUP_CALLS} calls={MEASURED_CALLS} pdf_pages=3\n"
    )
    try:
        results = _measure_latency(api_url, tenant_id) + _measure_job(web_url, tenant_id)
    except httpx.ConnectError as exc:
        write(f"NOT_RUN: {exc}\n")
        return EXIT_NOT_RUN
    except (MeasurementError, httpx.HTTPError, subprocess.CalledProcessError) as exc:
        write(f"FAIL: {exc}\n")
        return EXIT_FAIL
    for passed, text in results:
        write(f"{_verdict(passed=passed)} {text}\n")
    return EXIT_PASS if all(passed for passed, _ in results) else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
