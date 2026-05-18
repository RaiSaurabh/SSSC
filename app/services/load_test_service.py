from __future__ import annotations

import asyncio
import json
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime
from itertools import cycle, islice
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Candidate
from app.schemas import LoadTestStageSummary, LoadTestStartRequest, LoadTestStatusResponse


def _utcnow() -> datetime:
    return datetime.now(ZoneInfo("UTC"))


def _parse_stage(raw_stage: str) -> tuple[int, int]:
    stage = raw_stage.strip().lower()
    requests_text, concurrency_text = stage.split("x", 1)
    return int(requests_text), int(concurrency_text)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = (len(ordered) - 1) * pct
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


_LOAD_TEST_STATUS_PATH = Path(settings.pregenerated_pdf_dir) / "load_test_status.json"


def _write_status_file(response: LoadTestStatusResponse) -> None:
    _LOAD_TEST_STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    _LOAD_TEST_STATUS_PATH.write_text(response.model_dump_json(indent=2), encoding="utf-8")


def _read_status_file() -> LoadTestStatusResponse | None:
    if not _LOAD_TEST_STATUS_PATH.exists():
        return None
    payload = json.loads(_LOAD_TEST_STATUS_PATH.read_text(encoding="utf-8"))
    return LoadTestStatusResponse.model_validate(payload)


@dataclass
class _LoadTestRun:
    status: str
    internal_base_url: str
    candidate_payloads: list[dict[str, str]]
    min_success_rate: float
    timeout_seconds: float
    stages: list[LoadTestStageSummary]
    candidate_count: int
    started_at: datetime = field(default_factory=_utcnow)
    finished_at: datetime | None = None
    current_stage: str | None = None
    best_stable_stage: str | None = None
    best_stable_tps: float | None = None
    last_error: str | None = None
    task: asyncio.Task[None] | None = None

    def to_response(self) -> LoadTestStatusResponse:
        return LoadTestStatusResponse(
            status=self.status,
            internal_base_url=self.internal_base_url,
            candidate_count=self.candidate_count,
            min_success_rate=self.min_success_rate,
            started_at=self.started_at,
            finished_at=self.finished_at,
            current_stage=self.current_stage,
            best_stable_stage=self.best_stable_stage,
            best_stable_tps=self.best_stable_tps,
            last_error=self.last_error,
            stages=self.stages,
        )


_load_test_lock = asyncio.Lock()
_load_test_run: _LoadTestRun | None = None


async def _verify_health(client: httpx.AsyncClient, base_url: str) -> None:
    response = await client.get(f"{base_url.rstrip('/')}/health/ready")
    response.raise_for_status()


async def _send_request(
    client: httpx.AsyncClient,
    base_url: str,
    payload: dict[str, str],
    semaphore: asyncio.Semaphore,
) -> tuple[int, float]:
    async with semaphore:
        started_at = time.perf_counter()
        response = await client.post(f"{base_url.rstrip('/')}/admit-card-data", json=payload)
        latency_ms = (time.perf_counter() - started_at) * 1000
        return response.status_code, latency_ms


async def _run_stage(
    client: httpx.AsyncClient,
    base_url: str,
    candidate_payloads: list[dict[str, str]],
    stage_summary: LoadTestStageSummary,
) -> None:
    semaphore = asyncio.Semaphore(stage_summary.concurrency)
    payloads = list(islice(cycle(candidate_payloads), stage_summary.requests))

    stage_summary.status = "running"
    started_at = time.perf_counter()
    results = await asyncio.gather(
        *(_send_request(client, base_url, payload, semaphore) for payload in payloads),
        return_exceptions=True,
    )
    elapsed_seconds = time.perf_counter() - started_at

    latencies: list[float] = []
    success_count = 0
    failure_count = 0
    for result in results:
        if isinstance(result, Exception):
            failure_count += 1
            continue
        status_code, latency_ms = result
        latencies.append(latency_ms)
        if status_code == 200:
            success_count += 1
        else:
            failure_count += 1

    total_requests = len(results)
    stage_summary.success_count = success_count
    stage_summary.failure_count = failure_count
    stage_summary.success_rate = (success_count / total_requests * 100) if total_requests else 0.0
    stage_summary.elapsed_seconds = elapsed_seconds
    stage_summary.requests_per_second = total_requests / elapsed_seconds if elapsed_seconds > 0 else 0.0
    stage_summary.mean_latency_ms = statistics.fmean(latencies) if latencies else 0.0
    stage_summary.p95_latency_ms = _percentile(latencies, 0.95)
    stage_summary.status = "completed"


async def _run_load_test(run: _LoadTestRun) -> None:
    try:
        _write_status_file(run.to_response())
        timeout = httpx.Timeout(run.timeout_seconds)
        max_concurrency = max(stage.concurrency for stage in run.stages)
        limits = httpx.Limits(
            max_keepalive_connections=max_concurrency,
            max_connections=max_concurrency * 2,
        )
        async with httpx.AsyncClient(timeout=timeout, verify=False, limits=limits) as client:
            await _verify_health(client, run.internal_base_url)
            for stage in run.stages:
                run.current_stage = f"{stage.requests}x{stage.concurrency}"
                _write_status_file(run.to_response())
                await _run_stage(client, run.internal_base_url, run.candidate_payloads, stage)
                _write_status_file(run.to_response())

        stable_results = [stage for stage in run.stages if stage.success_rate >= run.min_success_rate]
        if stable_results:
            best = max(stable_results, key=lambda item: item.requests_per_second)
            run.best_stable_stage = f"{best.requests}x{best.concurrency}"
            run.best_stable_tps = best.requests_per_second
            run.status = "completed"
        else:
            run.status = "completed_with_errors"
            run.last_error = "No stage met the stability threshold."
    except Exception as exc:
        run.status = "failed"
        run.last_error = str(exc)
    finally:
        run.current_stage = None
        run.finished_at = _utcnow()
        _write_status_file(run.to_response())


async def _load_candidate_payloads(session: AsyncSession, candidate_limit: int) -> list[dict[str, str]]:
    result = await session.execute(
        select(Candidate.roll_number, Candidate.date_of_birth)
        .order_by(Candidate.roll_number)
        .limit(candidate_limit)
    )
    rows = result.all()
    return [
        {
            "roll_number": roll_number,
            "date_of_birth": date_of_birth.isoformat(),
        }
        for roll_number, date_of_birth in rows
    ]


async def start_load_test(session: AsyncSession, request: LoadTestStartRequest) -> LoadTestStatusResponse:
    global _load_test_run

    async with _load_test_lock:
        existing_status = _read_status_file()
        if existing_status is not None and existing_status.status == "running":
            return existing_status

        candidate_payloads = await _load_candidate_payloads(session, request.candidate_limit)
        if not candidate_payloads:
            raise ValueError("No candidate payloads were available for load testing.")

        stages = [
            LoadTestStageSummary(requests=requests, concurrency=concurrency)
            for requests, concurrency in (_parse_stage(stage) for stage in request.stages)
        ]
        run = _LoadTestRun(
            status="running",
            internal_base_url=settings.load_test_internal_base_url,
            candidate_payloads=candidate_payloads,
            min_success_rate=request.min_success_rate,
            timeout_seconds=request.timeout_seconds,
            stages=stages,
            candidate_count=len(candidate_payloads),
        )
        _write_status_file(run.to_response())
        run.task = asyncio.create_task(_run_load_test(run))
        _load_test_run = run
        return run.to_response()


async def get_load_test_status() -> LoadTestStatusResponse:
    status = _read_status_file()
    if status is not None:
        return status

    if _load_test_run is None:
        return LoadTestStatusResponse(
            status="idle",
            internal_base_url=settings.load_test_internal_base_url,
        )
    return _load_test_run.to_response()
