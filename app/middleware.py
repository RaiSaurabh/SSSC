from __future__ import annotations

import logging
import time

from fastapi import Request
from prometheus_client import Counter, Gauge, Histogram
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


logger = logging.getLogger("admit_card_app")

HTTP_REQUESTS_TOTAL = Counter(
    "admit_card_http_requests_total",
    "Total HTTP requests processed by the admit card application.",
    ["method", "path", "status_code"],
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "admit_card_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5),
)
HTTP_REQUESTS_IN_PROGRESS = Gauge(
    "admit_card_http_requests_in_progress",
    "Number of in-flight HTTP requests.",
    ["method", "path"],
)


class RequestLifecycleMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        started_at = time.perf_counter()
        path = request.url.path
        HTTP_REQUESTS_IN_PROGRESS.labels(request.method, path).inc()

        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled application error on %s %s", request.method, request.url.path)
            HTTP_REQUESTS_TOTAL.labels(request.method, path, "500").inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(request.method, path).observe(time.perf_counter() - started_at)
            HTTP_REQUESTS_IN_PROGRESS.labels(request.method, path).dec()
            return JSONResponse(
                status_code=500,
                content={"detail": "Something went wrong while preparing the admit card."},
            )

        duration_ms = (time.perf_counter() - started_at) * 1000
        route = request.scope.get("route")
        if route is not None and getattr(route, "path", None):
            path = route.path
        HTTP_REQUESTS_TOTAL.labels(request.method, path, str(response.status_code)).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(request.method, path).observe(duration_ms / 1000)
        HTTP_REQUESTS_IN_PROGRESS.labels(request.method, path).dec()
        response.headers["X-Process-Time-Ms"] = f"{duration_ms:.2f}"
        logger.info(
            "%s %s -> %s in %.2f ms",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response
