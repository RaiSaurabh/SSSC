from __future__ import annotations

import argparse
import asyncio
import math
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
class RequestResult:
    status_code: int
    latency_ms: float
    response_bytes: int
    error: str | None = None
    error_type: str | None = None
    response_content: bytes | None = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Async load test script for the admit-card data endpoint.",
    )
    parser.add_argument(
        "--base-url",
        required=True,
        help="Base URL of the deployed app, for example https://pet-admit-card.apps.example.com",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=100,
        help="Total number of requests to send. Default: 100",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=10,
        help="Number of concurrent in-flight requests. Default: 10",
    )
    parser.add_argument(
        "--roll-number",
        default="00801910",
        help="Candidate roll number to use for the test. Default: 00801910",
    )
    parser.add_argument(
        "--date-of-birth",
        default="2000-02-16",
        help="Candidate date of birth in YYYY-MM-DD format. Default: 2000-02-16",
    )
    parser.add_argument(
        "--use-seeded-dataset",
        action="store_true",
        help="Cycle through the seeded 500-candidate dataset instead of a single roll number.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Request timeout in seconds. Default: 60",
    )
    parser.add_argument(
        "--skip-health-check",
        action="store_true",
        help="Skip the preflight health/ready check before the load test begins.",
    )
    parser.add_argument(
        "--save-sample-pdf",
        default="",
        help="Optional output path to save the first successful PDF response.",
    )
    parser.add_argument(
        "--disable-keepalive",
        action="store_true",
        help="Disable HTTP keep-alive reuse by closing connections after each request.",
    )
    return parser


def build_payloads(args: argparse.Namespace) -> list[dict[str, Any]]:
    if not args.use_seeded_dataset:
        return [
            {
                "roll_number": args.roll_number,
                "date_of_birth": args.date_of_birth,
            }
            for _ in range(args.requests)
        ]

    seeded_candidates = build_sample_candidates()
    if not seeded_candidates:
        raise SystemExit("No seeded candidates were available for dataset mode")

    payloads = [
        {
            "roll_number": candidate.roll_number,
            "date_of_birth": candidate.date_of_birth.isoformat(),
        }
        for candidate in islice(cycle(seeded_candidates), args.requests)
    ]
    return payloads


async def verify_health(client: httpx.AsyncClient, base_url: str) -> None:
    response = await client.get(f"{base_url.rstrip('/')}/health/ready")
    response.raise_for_status()


async def send_request(
    client: httpx.AsyncClient,
    base_url: str,
    payload: dict[str, Any],
    semaphore: asyncio.Semaphore,
    disable_keepalive: bool,
) -> RequestResult:
    async with semaphore:
        started_at = time.perf_counter()
        try:
            response = await client.post(
                f"{base_url.rstrip('/')}/admit-card-data",
                json=payload,
                headers={"Connection": "close"} if disable_keepalive else None,
            )
            latency_ms = (time.perf_counter() - started_at) * 1000
            return RequestResult(
                status_code=response.status_code,
                latency_ms=latency_ms,
                response_bytes=len(response.content),
                error=None if response.is_success else response.text[:200],
                response_content=response.content if response.status_code == 200 else None,
            )
        except Exception as exc:
            latency_ms = (time.perf_counter() - started_at) * 1000
            error_message = str(exc).strip() or repr(exc)
            return RequestResult(
                status_code=0,
                latency_ms=latency_ms,
                response_bytes=0,
                error=error_message,
                error_type=type(exc).__name__,
                response_content=None,
            )


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    ordered = sorted(values)
    rank = (len(ordered) - 1) * pct
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def print_summary(results: list[RequestResult], duration_seconds: float) -> None:
    latencies = [item.latency_ms for item in results]
    successes = [item for item in results if item.status_code == 200]
    failures = [item for item in results if item.status_code != 200]
    total_bytes = sum(item.response_bytes for item in successes)
    throughput = len(results) / duration_seconds if duration_seconds > 0 else 0.0

    print("\nLoad Test Summary")
    print("-----------------")
    print(f"Total requests:        {len(results)}")
    print(f"Successful requests:   {len(successes)}")
    print(f"Failed requests:       {len(failures)}")
    print(f"Success rate:          {(len(successes) / len(results) * 100):.2f}%" if results else "Success rate:          0.00%")
    print(f"Elapsed time:          {duration_seconds:.2f}s")
    print(f"Requests/sec:          {throughput:.2f}")
    print(f"Transferred bytes:     {total_bytes}")
    print(f"Mean latency:          {statistics.fmean(latencies):.2f} ms" if latencies else "Mean latency:          0.00 ms")
    print(f"Median latency:        {statistics.median(latencies):.2f} ms" if latencies else "Median latency:        0.00 ms")
    print(f"P95 latency:           {percentile(latencies, 0.95):.2f} ms")
    print(f"P99 latency:           {percentile(latencies, 0.99):.2f} ms")
    print(f"Max latency:           {max(latencies):.2f} ms" if latencies else "Max latency:           0.00 ms")

    if failures:
        print("\nFailure samples")
        print("---------------")
        for item in failures[:10]:
            failure_label = item.error_type or "HTTPError"
            print(
                f"status={item.status_code} latency={item.latency_ms:.2f}ms "
                f"error_type={failure_label} error={item.error}"
            )


def save_sample_pdf(results: list[RequestResult], output_path: str) -> bool:
    if not output_path:
        return False

    for item in results:
        if item.status_code == 200 and item.response_content:
            target = Path(output_path).expanduser().resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(item.response_content)
            print(f"\nSaved sample PDF to: {target}")
            return True

    print("\nNo successful PDF response was available to save.")
    return False


async def main() -> int:
    args = build_parser().parse_args()

    if args.requests <= 0:
        raise SystemExit("--requests must be greater than 0")
    if args.concurrency <= 0:
        raise SystemExit("--concurrency must be greater than 0")

    payloads = build_payloads(args)
    semaphore = asyncio.Semaphore(args.concurrency)

    timeout = httpx.Timeout(args.timeout)
    limits = httpx.Limits(
        max_keepalive_connections=0 if args.disable_keepalive else args.concurrency,
        max_connections=args.concurrency * 2,
    )

    async with httpx.AsyncClient(timeout=timeout, verify=True, limits=limits) as client:
        if not args.skip_health_check:
            print("Running readiness check...")
            await verify_health(client, args.base_url)
            print("Readiness check passed.")

        print(
            f"Starting load test: requests={args.requests}, concurrency={args.concurrency}, "
            f"target={args.base_url.rstrip('/')}/admit-card-data"
        )
        if args.use_seeded_dataset:
            print("Using seeded dataset mode: cycling through the 500 dummy candidates.")
        else:
            print(f"Using single-candidate mode: roll_number={args.roll_number}, date_of_birth={args.date_of_birth}")
        if args.disable_keepalive:
            print("Connection reuse disabled: sending requests with Connection: close.")
        started_at = time.perf_counter()
        tasks = [
            send_request(
                client=client,
                base_url=args.base_url,
                payload=payload,
                semaphore=semaphore,
                disable_keepalive=args.disable_keepalive,
            )
            for payload in payloads
        ]
        results = await asyncio.gather(*tasks)
        duration_seconds = time.perf_counter() - started_at

    print_summary(results, duration_seconds)
    save_sample_pdf(results, args.save_sample_pdf)
    return 0 if all(item.status_code == 200 for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
