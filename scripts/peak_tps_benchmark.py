from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from dataclasses import dataclass
from itertools import cycle, islice
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.seed import build_sample_candidates


@dataclass(slots=True)
class StageResult:
    requests: int
    concurrency: int
    success_count: int
    failure_count: int
    success_rate: float
    elapsed_seconds: float
    requests_per_second: float
    mean_latency_ms: float
    p95_latency_ms: float


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ramp benchmark to estimate best stable TPS for the admit-card service.",
    )
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument(
        "--stages",
        default="500x25,1000x50,1500x100,2000x150,3000x200",
        help="Comma-separated stages in the form requestsxconcurrency.",
    )
    parser.add_argument(
        "--min-success-rate",
        type=float,
        default=99.0,
        help="Minimum success rate percentage to count a stage as stable.",
    )
    return parser


def parse_stages(value: str) -> list[tuple[int, int]]:
    stages: list[tuple[int, int]] = []
    for raw_stage in value.split(","):
        stage = raw_stage.strip().lower()
        if not stage:
            continue
        try:
            requests_text, concurrency_text = stage.split("x", 1)
            stages.append((int(requests_text), int(concurrency_text)))
        except Exception as exc:
            raise SystemExit(f"Invalid stage format: {raw_stage}") from exc
    if not stages:
        raise SystemExit("At least one stage is required")
    return stages


def build_payloads(requests: int) -> list[dict[str, Any]]:
    seeded_candidates = build_sample_candidates()
    if not seeded_candidates:
        raise SystemExit("No seeded candidates were available for dataset mode")
    return [
        {
            "roll_number": candidate.roll_number,
            "date_of_birth": candidate.date_of_birth.isoformat(),
        }
        for candidate in islice(cycle(seeded_candidates), requests)
    ]


async def verify_health(client: httpx.AsyncClient, base_url: str) -> None:
    response = await client.get(f"{base_url.rstrip('/')}/health/ready")
    response.raise_for_status()


async def send_request(
    client: httpx.AsyncClient,
    base_url: str,
    payload: dict[str, Any],
    semaphore: asyncio.Semaphore,
) -> tuple[int, float]:
    async with semaphore:
        started_at = time.perf_counter()
        response = await client.post(f"{base_url.rstrip('/')}/admit-card-data", json=payload)
        latency_ms = (time.perf_counter() - started_at) * 1000
        return response.status_code, latency_ms


def percentile(values: list[float], pct: float) -> float:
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


async def run_stage(client: httpx.AsyncClient, base_url: str, requests: int, concurrency: int) -> StageResult:
    payloads = build_payloads(requests)
    semaphore = asyncio.Semaphore(concurrency)
    started_at = time.perf_counter()
    results = await asyncio.gather(
        *(send_request(client, base_url, payload, semaphore) for payload in payloads),
        return_exceptions=True,
    )
    elapsed_seconds = time.perf_counter() - started_at

    status_codes: list[int] = []
    latencies: list[float] = []
    for result in results:
        if isinstance(result, Exception):
            status_codes.append(0)
            continue
        status_code, latency_ms = result
        status_codes.append(status_code)
        latencies.append(latency_ms)

    success_count = sum(1 for code in status_codes if code == 200)
    failure_count = len(status_codes) - success_count
    success_rate = (success_count / len(status_codes) * 100) if status_codes else 0.0
    requests_per_second = len(status_codes) / elapsed_seconds if elapsed_seconds > 0 else 0.0

    return StageResult(
        requests=requests,
        concurrency=concurrency,
        success_count=success_count,
        failure_count=failure_count,
        success_rate=success_rate,
        elapsed_seconds=elapsed_seconds,
        requests_per_second=requests_per_second,
        mean_latency_ms=statistics.fmean(latencies) if latencies else 0.0,
        p95_latency_ms=percentile(latencies, 0.95),
    )


def print_stage(result: StageResult) -> None:
    print(f"\nStage {result.requests} requests x concurrency {result.concurrency}")
    print("-" * 48)
    print(f"Successes:        {result.success_count}")
    print(f"Failures:         {result.failure_count}")
    print(f"Success rate:     {result.success_rate:.2f}%")
    print(f"Elapsed time:     {result.elapsed_seconds:.2f}s")
    print(f"Requests/sec:     {result.requests_per_second:.2f}")
    print(f"Mean latency:     {result.mean_latency_ms:.2f} ms")
    print(f"P95 latency:      {result.p95_latency_ms:.2f} ms")


async def main() -> int:
    args = build_parser().parse_args()
    stages = parse_stages(args.stages)

    timeout = httpx.Timeout(args.timeout)
    max_concurrency = max(concurrency for _, concurrency in stages)
    limits = httpx.Limits(
        max_keepalive_connections=max_concurrency,
        max_connections=max_concurrency * 2,
    )

    async with httpx.AsyncClient(timeout=timeout, verify=False, limits=limits) as client:
        print("Running readiness check...")
        await verify_health(client, args.base_url)
        print("Readiness check passed.")

        stage_results: list[StageResult] = []
        for requests, concurrency in stages:
            result = await run_stage(client, args.base_url, requests, concurrency)
            stage_results.append(result)
            print_stage(result)

    stable_results = [result for result in stage_results if result.success_rate >= args.min_success_rate]
    best_result = max(stable_results, key=lambda item: item.requests_per_second) if stable_results else None

    print("\nPeak TPS Summary")
    print("----------------")
    print(f"Minimum stable success rate: {args.min_success_rate:.2f}%")
    if best_result is None:
        print("No stage met the stability threshold.")
        return 1

    print(f"Best stable stage:          {best_result.requests}x{best_result.concurrency}")
    print(f"Best stable TPS:            {best_result.requests_per_second:.2f}")
    print(f"Best stable mean latency:   {best_result.mean_latency_ms:.2f} ms")
    print(f"Best stable P95 latency:    {best_result.p95_latency_ms:.2f} ms")
    print(f"Best stable success rate:   {best_result.success_rate:.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
