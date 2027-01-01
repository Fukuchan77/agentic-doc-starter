"""Tests for the NFR calculations, parsers, and measurement runner."""
# ruff: noqa: S101, D103

from __future__ import annotations

import importlib.util
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents.document_analyzer import PydanticAiDocumentAnalyzer
from app.config.settings import Settings
from app.main import AppOverrides, create_app
from tests.support.fake_models import FakeDocumentModel

MODULE_PATH = Path(__file__).resolve().parents[1] / "manual" / "measure_nfr.py"


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("measure_nfr", MODULE_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_nearest_rank_p95_and_threshold_boundary() -> None:
    mod = _load_module()
    samples = [float(i) for i in range(1, 201)]
    assert mod.nearest_rank_p95(samples) == 190.0

    passed_exact, p95_exact = mod.evaluate_latency_p95([200.0] * 200)
    assert passed_exact is True
    assert p95_exact == 200.0

    passed_over, p95_over = mod.evaluate_latency_p95([200.001] * 200)
    assert passed_over is False
    assert p95_over == 200.001

    with pytest.raises(ValueError, match="empty"):
        mod.nearest_rank_p95([])


def test_peak_memory_and_end_to_end_thresholds() -> None:
    mod = _load_module()
    ok, peak = mod.evaluate_peak_memory_gb([10.0, 12.0, 14.0], [1.0, 2.0, 1.5])
    assert ok is True
    assert peak == 15.5

    over, peak_over = mod.evaluate_peak_memory_gb([14.0], [1.6])
    assert over is False
    assert peak_over == pytest.approx(15.6)

    assert mod.evaluate_end_to_end_seconds(180.0) is True
    assert mod.evaluate_end_to_end_seconds(180.1) is False


MACOS_PS = """\
    1     0  20000 /sbin/launchd
  100     1  10000 mise run dev:api
  101   100 102400 python uvicorn --factory app.main:create_app --reload
  102   101 204800 python -c from multiprocessing.spawn import spawn_main
  200     1  51200 /Applications/Ollama.app/Contents/Resources/ollama serve
  201   200 409600 /tmp/runner --model x
  300     1 999999 /Applications/Browser.app/Contents/MacOS/Browser
"""
LINUX_PS = """\
  100     1  10000 mise run dev:web
  101   100 102400 node next dev
  400     1  30000 /usr/bin/containerd-shim-runc-v2 -id abc
  401   400 500000 inngest dev ollama
"""


def test_ps_sum_covers_stack_descendants_only() -> None:
    mod = _load_module()
    assert mod.sum_stack_memory_kib(MACOS_PS) == 10000 + 102400 + 204800 + 51200 + 409600


def test_ps_sum_leaves_container_processes_to_docker_stats() -> None:
    mod = _load_module()
    assert mod.sum_stack_memory_kib(LINUX_PS) == 10000 + 102400


MACOS_TOP = """\
Processes: 631 total, 2 running, 629 sleeping, 3099 threads
PhysMem: 6348M used (1794M wired, 932M compressor), 9463M unused.

PID   MEM
300   900M
201   5G+
200   60M-
102   512K
101   2048B
"""


def test_footprint_replaces_rss_so_gpu_memory_is_counted() -> None:
    mod = _load_module()
    footprints = mod.parse_top_footprint_kib(MACOS_TOP)
    assert footprints == {
        300: 900 * 1024,
        201: 5 * 1024**2,
        200: 60 * 1024,
        102: 512,
        101: 2,
    }
    # 100 ended before `top` ran, so its RSS stays; 300 is not part of the stack.
    expected = 10000 + 2 + 512 + 60 * 1024 + 5 * 1024**2
    assert mod.sum_stack_memory_kib(MACOS_PS, footprints) == expected


def test_footprint_parser_refuses_output_without_processes() -> None:
    mod = _load_module()
    with pytest.raises(ValueError, match="top"):
        mod.parse_top_footprint_kib("Processes: 631 total\n\nPID   MEM\n")


@pytest.mark.parametrize(
    ("system", "host_kib"),
    [
        ("Darwin", 10000 + 2 + 512 + 60 * 1024 + 5 * 1024**2),
        ("Linux", 10000 + 102400 + 204800 + 51200 + 409600),
    ],
)
def test_sampler_reads_the_footprint_on_macos_only(
    monkeypatch: pytest.MonkeyPatch, system: str, host_kib: int
) -> None:
    mod = _load_module()
    answers = {"ps": MACOS_PS, "docker": "512MiB / 1GiB\n"}
    if system == "Darwin":
        answers["top"] = MACOS_TOP
    monkeypatch.setattr(mod.platform, "system", lambda: system)
    monkeypatch.setattr(mod, "_run_command", lambda name, *_args: answers[name])
    with mod.MemorySampler() as sampler:
        pass
    assert sampler.error is None
    assert sampler.host_gb[0] == pytest.approx(host_kib * 1024 / 1e9)


def test_docker_stats_units() -> None:
    mod = _load_module()
    docker_sample = "1.5GiB / 2GiB\n512MiB / 1GiB\n1024KiB / 256MiB\n"
    assert mod.parse_docker_stats_mib(docker_sample) == pytest.approx(1536.0 + 512.0 + 1.0)
    with pytest.raises(ValueError, match="unit"):
        mod.parse_docker_stats_mib("7furlongs / 1GiB")


def _agent_api_client() -> TestClient:
    settings = Settings(app_env="local", access_guard="dev_headers")
    model = FakeDocumentModel(
        default_category="operating_expense",
        default_summary="summary",
        default_confidence=0.9,
        timeout_delay_seconds=0.0,
    )
    analyzer = PydanticAiDocumentAnalyzer(settings=settings, model=model.as_function_model())
    return TestClient(create_app(AppOverrides(settings=settings, analyzer=analyzer)))


def test_latency_run_walks_the_real_api_and_drops_warmup_calls() -> None:
    mod = _load_module()
    with _agent_api_client() as client:
        run = mod.LatencyRun(client, "tenant-nfr-test", warmup=2, measured=3)
        samples = run.run()
        jobs = client.get(
            "/api/v1/approvals/pending",
            headers={
                "X-Dev-Tenant-Id": "tenant-nfr-test",
                "X-Dev-Actor-Id": "someone",
                "X-Dev-Roles": "approver",
            },
        )
    assert set(samples) == {
        "register",
        "dispatched",
        "get_job",
        "status",
        "pending",
        "decide",
        "ledger",
        "commit",
    }
    for name, all_calls in run.timings.items():
        assert len(all_calls) == 5, name
        assert samples[name] == all_calls[2:], name
    assert jobs.json() == []


class _InFlightClient:
    """Forward requests to the real client and record how many overlap."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self._lock = threading.Lock()
        self._in_flight = 0
        self.calls = 0
        self.peak = 0

    def request(self, *args: Any, **kwargs: Any) -> httpx.Response:
        with self._lock:
            self.calls += 1
            self._in_flight += 1
            self.peak = max(self.peak, self._in_flight)
        try:
            # Hold the slot long enough for a parallel caller to overlap.
            time.sleep(0.005)
            return self._client.request(*args, **kwargs)
        finally:
            with self._lock:
                self._in_flight -= 1


def test_latency_run_sends_one_request_at_a_time() -> None:
    mod = _load_module()
    with _agent_api_client() as client:
        counting = _InFlightClient(client)
        mod.LatencyRun(counting, "tenant-nfr-test", warmup=1, measured=3).run()
    assert counting.calls >= 4 * len(mod.LATENCY_ENDPOINTS)
    assert counting.peak == 1


def test_latency_run_stops_when_the_model_would_be_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    monkeypatch.setattr(mod, "NON_ASCII_SKIP_LLM_TEXT_LEN", 100)
    with (
        _agent_api_client() as client,
        pytest.raises(mod.MeasurementError, match="context budget"),
    ):
        mod.LatencyRun(client, "tenant-nfr-test", warmup=0, measured=1).run()


def test_plan_matches_the_required_sample_counts() -> None:
    mod = _load_module()
    assert (mod.WARMUP_CALLS, mod.MEASURED_CALLS) == (20, 200)
    assert mod.MEMORY_SAMPLE_INTERVAL_SECONDS == 1.0


def _job_client(statuses: list[str]) -> httpx.Client:
    remaining = iter(statuses)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/dev/identity":
            return httpx.Response(204)
        if request.method == "POST":
            assert b"%PDF-" in request.read()
            return httpx.Response(202, json={"jobId": "job-1", "status": "queued"})
        return httpx.Response(200, json={"jobId": "job-1", "status": next(remaining)})

    return httpx.Client(base_url="http://web.test", transport=httpx.MockTransport(handle))


def test_run_one_job_waits_for_approval_or_a_terminal_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_module()
    monkeypatch.setattr(mod, "POLL_INTERVAL_SECONDS", 0.0)
    ok = _job_client(["queued", "parsing", "awaiting_approval"])
    assert mod.run_one_job(ok, "t", b"%PDF-1.4", 5.0)[0] == "awaiting_approval"
    assert mod.run_one_job(_job_client(["failed"]), "t", b"%PDF-1.4", 5.0)[0] == "failed"
    assert mod.run_one_job(_job_client(["parsing"]), "t", b"%PDF-1.4", -1.0)[0] == "parsing"


def _finished_job_client(check_codes: list[str] | None) -> httpx.Client:
    """A web app whose job reaches approval; `None` leaves the job out of the pending list."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/dev/identity":
            return httpx.Response(204)
        if request.url.path == "/api/approvals":
            checks = [{"rule_code": code} for code in check_codes or []]
            item = {"jobId": "job-1", "proposal": {"deterministic_checks": checks}}
            return httpx.Response(200, json=[] if check_codes is None else [item])
        if request.method == "POST":
            return httpx.Response(202, json={"jobId": "job-1", "status": "queued"})
        return httpx.Response(200, json={"jobId": "job-1", "status": "awaiting_approval"})

    return httpx.Client(base_url="http://web.test", transport=httpx.MockTransport(handle))


@pytest.mark.parametrize(
    ("check_codes", "passed"),
    [
        (["AMOUNT_ARITHMETIC"], True),
        (["LLM_ANALYSIS_FAILED"], False),
        (["DOCUMENT_EXCEEDS_CONTEXT"], False),
    ],
)
def test_a_job_routed_to_manual_review_without_analysis_is_not_a_pass(
    monkeypatch: pytest.MonkeyPatch, check_codes: list[str], passed: bool
) -> None:
    mod = _load_module()
    answers = {"ps": MACOS_PS, "docker": "512MiB / 1GiB\n"}
    monkeypatch.setattr(mod.platform, "system", lambda: "Linux")
    monkeypatch.setattr(mod, "_run_command", lambda name, *_args: answers[name])
    monkeypatch.setattr(mod, "make_sample_pdf", lambda: b"%PDF-1.4")
    client = _finished_job_client(check_codes)
    monkeypatch.setattr(mod.httpx, "Client", lambda **_kwargs: client)
    results = mod._measure_job("http://web.test", "t")
    analysis = [ok for ok, text in results if text.startswith("analysis:")]
    assert analysis == [passed]


def test_a_finished_job_missing_from_the_pending_list_stops_the_measurement() -> None:
    mod = _load_module()
    with pytest.raises(mod.MeasurementError, match="pending"):
        mod.check_analysis(_finished_job_client(None), "t", "job-1")


def test_sample_pdf_has_three_pages() -> None:
    pdf = _load_module().make_sample_pdf()
    assert pdf.startswith(b"%PDF-")
    assert b"/Count 3" in pdf


def test_main_exit_codes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _load_module()

    def outcome(latency: object, job: object) -> int:
        def answer(value: object) -> Any:
            def call(*_args: object) -> object:
                if isinstance(value, Exception):
                    raise value
                return value

            return call

        monkeypatch.setattr(mod, "_measure_latency", answer(latency))
        monkeypatch.setattr(mod, "_measure_job", answer(job))
        return mod.main()

    assert outcome([(True, "a")], [(True, "b")]) == 0
    assert outcome([(True, "a")], [(False, "b")]) == 1
    assert "FAIL b" in capsys.readouterr().out
    assert outcome(mod.MeasurementError("bad"), []) == 1
    assert outcome(httpx.ConnectError("refused"), []) == 3
    assert "NOT_RUN" in capsys.readouterr().out
