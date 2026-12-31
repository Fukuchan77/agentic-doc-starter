"""Unit tests for Document Service runtime (ParserProvider and ParseLimiter)."""

from __future__ import annotations

import ast
import inspect
import threading
import time
from typing import TYPE_CHECKING

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import DocSettings
from app.errors import ParserOverloaded
from app.grounding import EvidenceBox
from app.main import DocAppOverrides, create_app
from app.parsing import ParsedChunk, ParsedDocument
from app.runtime import ParseLimiter, ParserProvider

if TYPE_CHECKING:
    from pathlib import Path


class _CountingParser:
    def __init__(self, instance_id: int) -> None:
        self.instance_id = instance_id

    def parse(self, path: Path) -> ParsedDocument:
        return ParsedDocument(
            chunks=[
                ParsedChunk(
                    node_id=f"chunk-{self.instance_id}",
                    text=f"parsed {path.name}",
                    evidence=[
                        EvidenceBox(
                            page_number=1,
                            x0=0.1,
                            y0=0.1,
                            x1=0.5,
                            y1=0.2,
                            snippet="parsed",
                        )
                    ],
                )
            ]
        )


def test_parser_provider_constructs_once_across_100_calls() -> None:
    calls = 0

    def factory(_settings: DocSettings) -> _CountingParser:
        nonlocal calls
        calls += 1
        return _CountingParser(calls)

    provider = ParserProvider(settings=DocSettings(), parser_factory=factory)
    first = provider.get()
    for _ in range(99):
        assert provider.get() is first
    assert calls == 1


def test_parser_provider_is_thread_safe_for_lazy_init() -> None:
    calls = 0
    started = threading.Barrier(8)

    def factory(_settings: DocSettings) -> _CountingParser:
        nonlocal calls
        time.sleep(0.02)
        calls += 1
        return _CountingParser(calls)

    provider = ParserProvider(settings=DocSettings(), parser_factory=factory)
    results: list[object] = []
    lock = threading.Lock()

    def worker() -> None:
        started.wait()
        parser = provider.get()
        with lock:
            results.append(parser)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert calls == 1
    assert len(results) == 8
    assert all(item is results[0] for item in results)


def test_app_reuses_single_converter_across_100_requests() -> None:
    calls = 0

    def factory(_settings: DocSettings) -> _CountingParser:
        nonlocal calls
        calls += 1
        return _CountingParser(calls)

    application = create_app(DocAppOverrides(parser_factory=factory))
    with TestClient(application) as client:
        for _ in range(100):
            response = client.post(
                "/api/v1/parse",
                files={"file": ("doc.pdf", b"%PDF-1.7 sample", "application/pdf")},
            )
            assert response.status_code == 200

    assert calls == 1


def test_distinct_apps_do_not_share_parser_instance() -> None:
    calls = 0

    def factory(_settings: DocSettings) -> _CountingParser:
        nonlocal calls
        calls += 1
        return _CountingParser(calls)

    app_a = create_app(DocAppOverrides(parser_factory=factory))
    app_b = create_app(DocAppOverrides(parser_factory=factory))

    parser_a = app_a.state.parser_provider.get()
    parser_b = app_b.state.parser_provider.get()
    assert parser_a is not parser_b
    assert calls == 2


def test_runtime_and_main_do_not_use_global_statement() -> None:
    import app.main as main_module
    import app.runtime as runtime_module

    for module in (main_module, runtime_module):
        tree = ast.parse(inspect.getsource(module))
        globals_found = [node for node in ast.walk(tree) if isinstance(node, ast.Global)]
        assert globals_found == [], f"Unexpected global statement in {module.__name__}"
        assert not hasattr(module, "_cached_parser")


async def _run_concurrent_parses(
    limiter: ParseLimiter,
    count: int,
    work_seconds: float,
) -> int:
    active = 0
    peak_active = 0
    guard = threading.Lock()
    entered_first = threading.Event()

    def _work() -> str:
        nonlocal active, peak_active
        with guard:
            active += 1
            peak_active = max(peak_active, active)
            entered_first.set()
        time.sleep(work_seconds)
        with guard:
            active -= 1
        return "ok"

    async def _call() -> None:
        result = await limiter.run(_work)
        assert result == "ok"

    async with anyio.create_task_group() as task_group:
        for _ in range(count):
            task_group.start_soon(_call)

    return peak_active


@pytest.mark.asyncio
async def test_parse_limiter_serializes_when_concurrency_is_one() -> None:
    limiter = ParseLimiter(max_concurrency=1, acquire_timeout_seconds=5.0)
    peak = await _run_concurrent_parses(limiter, count=2, work_seconds=0.05)
    assert peak == 1


@pytest.mark.asyncio
async def test_parse_limiter_allows_two_concurrent_parses_when_concurrency_is_two() -> None:
    limiter = ParseLimiter(max_concurrency=2, acquire_timeout_seconds=5.0)
    peak = await _run_concurrent_parses(limiter, count=2, work_seconds=0.08)
    assert peak == 2


@pytest.mark.asyncio
async def test_parse_limiter_raises_overloaded_on_acquire_timeout() -> None:
    limiter = ParseLimiter(max_concurrency=1, acquire_timeout_seconds=0.2)
    started = threading.Event()
    release = threading.Event()

    def _blocking_work() -> str:
        started.set()
        release.wait(timeout=5.0)
        return "done"

    async def _holder() -> None:
        await limiter.run(_blocking_work)

    try:
        async with anyio.create_task_group() as task_group:
            task_group.start_soon(_holder)
            while not started.is_set():
                await anyio.sleep(0.01)

            with pytest.raises(ParserOverloaded):
                await limiter.run(lambda: "second")

            release.set()
    finally:
        release.set()


@pytest.mark.asyncio
async def test_parse_endpoint_returns_503_with_no_store_when_limiter_times_out() -> None:
    started = threading.Event()
    release = threading.Event()

    class _BlockingParser:
        def parse(self, path: Path) -> ParsedDocument:
            started.set()
            release.wait(timeout=5.0)
            return ParsedDocument(chunks=[ParsedChunk(node_id="c-1", text=path.name, evidence=[])])

    settings = DocSettings(local_ram_profile="16gb", doc_max_concurrency=1)
    application = create_app(
        DocAppOverrides(
            settings=settings,
            parser=_BlockingParser(),
            acquire_timeout_seconds=0.2,
        )
    )

    transport = httpx.ASGITransport(app=application)
    results: dict[str, httpx.Response] = {}

    async def _post(key: str, client: httpx.AsyncClient) -> None:
        results[key] = await client.post(
            "/api/v1/parse",
            files={"file": (f"{key}.pdf", b"%PDF-1.7 sample", "application/pdf")},
        )

    try:
        async with (
            httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
            anyio.create_task_group() as task_group,
        ):
            task_group.start_soon(_post, "first", client)
            while not started.is_set():
                await anyio.sleep(0.01)
            await _post("second", client)
            release.set()
    finally:
        release.set()

    assert results["first"].status_code == 200
    assert results["first"].headers.get("cache-control") == "no-store"
    assert results["second"].status_code == 503
    assert results["second"].headers.get("cache-control") == "no-store"
    body = results["second"].json()
    assert body["code"] == "SERVICE_UNAVAILABLE"
    assert isinstance(body["message"], str)


@pytest.mark.parametrize(
    ("max_concurrency", "acquire_timeout_seconds", "expected_msg"),
    [
        (0, 30.0, "max_concurrency"),
        (1, 0.0, "acquire_timeout_seconds"),
        (1, -1.0, "acquire_timeout_seconds"),
    ],
)
def test_parse_limiter_rejects_invalid_arguments(
    max_concurrency: int,
    acquire_timeout_seconds: float,
    expected_msg: str,
) -> None:
    with pytest.raises(ValueError, match=expected_msg):
        ParseLimiter(
            max_concurrency=max_concurrency,
            acquire_timeout_seconds=acquire_timeout_seconds,
        )
