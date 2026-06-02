"""
BotPlexus load-test harness.

Hits SAFE endpoints (no OpenAI billing, no Stripe, no destructive writes):
  /health                          — liveness, no DB
  /ready                           — readiness, DB ping
  /api/widget/config?project_id=…  — DB read, cached
  /widget.v1.js                    — static JS bundle

Reports throughput (req/s), latency percentiles, and error rates.

Usage:
    python scripts/load_test.py --url http://127.0.0.1:5056 \\
                                --project-id <UUID> \\
                                --concurrency 50 \\
                                --duration 30

Tip: don't point this at a real RAG/agentic endpoint unless you want to
burn OpenAI credits. The harness deliberately stays read-only.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import httpx


@dataclass
class EndpointResult:
    name: str
    total: int = 0
    errors: int = 0
    status_counts: dict[int, int] = field(default_factory=dict)
    latencies_ms: list[float] = field(default_factory=list)

    def add(self, status: int, latency_ms: float, error: bool) -> None:
        self.total += 1
        if error:
            self.errors += 1
        self.status_counts[status] = self.status_counts.get(status, 0) + 1
        self.latencies_ms.append(latency_ms)

    def pct(self, p: float) -> float:
        if not self.latencies_ms:
            return 0.0
        s = sorted(self.latencies_ms)
        idx = max(0, min(len(s) - 1, int(round(p * (len(s) - 1)))))
        return s[idx]

    def report(self, duration_s: float) -> str:
        if not self.latencies_ms:
            return f"{self.name}: NO REQUESTS"
        rps = self.total / max(duration_s, 0.001)
        err_pct = (self.errors / max(self.total, 1)) * 100
        return (
            f"{self.name:<40s} "
            f"n={self.total:>6d}  "
            f"rps={rps:>7.1f}  "
            f"err={err_pct:>5.2f}%  "
            f"p50={self.pct(0.50):>7.1f}ms  "
            f"p95={self.pct(0.95):>7.1f}ms  "
            f"p99={self.pct(0.99):>7.1f}ms  "
            f"max={max(self.latencies_ms):>7.1f}ms"
        )


async def hit(client: httpx.AsyncClient, method: str, path: str, **kwargs):
    t0 = time.perf_counter()
    try:
        resp = await client.request(method, path, **kwargs)
        latency_ms = (time.perf_counter() - t0) * 1000
        return resp.status_code, latency_ms, resp.status_code >= 500
    except Exception:
        latency_ms = (time.perf_counter() - t0) * 1000
        return 0, latency_ms, True


async def worker(
    client: httpx.AsyncClient,
    endpoints: list[tuple[str, Callable[[httpx.AsyncClient], Awaitable]]],
    results: dict[str, EndpointResult],
    end_time: float,
):
    i = 0
    while time.perf_counter() < end_time:
        name, fn = endpoints[i % len(endpoints)]
        status, latency, error = await fn(client)
        results[name].add(status, latency, error)
        i += 1


async def run_load_test(
    base_url: str,
    project_id: str | None,
    concurrency: int,
    duration_s: int,
):
    # Define the workload — weighted by realistic frequency.
    # Widget config gets the most traffic (every page load).
    async def f_health(c):
        return await hit(c, "GET", "/health")

    async def f_ready(c):
        return await hit(c, "GET", "/ready")

    async def f_widget_js(c):
        return await hit(c, "GET", "/widget.v1.js")

    async def f_widget_config(c):
        return await hit(c, "GET", f"/api/widget/config?project_id={project_id}")

    endpoints = [
        ("GET /health", f_health),
        ("GET /widget.v1.js", f_widget_js),
        ("GET /widget.v1.js", f_widget_js),  # weighted ×2 — every widget load
        ("GET /api/widget/config", f_widget_config),
        ("GET /api/widget/config", f_widget_config),  # weighted ×2
        ("GET /ready", f_ready),
    ]
    if project_id is None:
        endpoints = [(n, f) for n, f in endpoints if "config" not in n]

    results: dict[str, EndpointResult] = {n: EndpointResult(name=n) for n, _ in endpoints}

    print(f"[load] target {base_url}  concurrency={concurrency}  duration={duration_s}s")
    print(f"[load] workload: {[n for n, _ in endpoints]}")
    print(f"[load] starting…")

    # Warm-up
    async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as warm:
        for name, fn in endpoints:
            await fn(warm)

    end_time = time.perf_counter() + duration_s
    t0 = time.perf_counter()

    limits = httpx.Limits(max_connections=concurrency * 2, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base_url, timeout=15.0, limits=limits) as client:
        await asyncio.gather(*[
            worker(client, endpoints, results, end_time)
            for _ in range(concurrency)
        ])
    actual_duration = time.perf_counter() - t0

    total_requests = sum(r.total for r in results.values())
    total_errors = sum(r.errors for r in results.values())
    overall_rps = total_requests / max(actual_duration, 0.001)
    print(f"\n[load] -- results ({actual_duration:.1f}s, {total_requests} requests) ──")
    print(f"[load] overall: {overall_rps:.1f} req/s, errors={total_errors} ({100 * total_errors / max(total_requests, 1):.2f}%)")
    print()
    for name, r in results.items():
        print(r.report(actual_duration))
    print()
    print("[load] status breakdown:")
    for name, r in results.items():
        print(f"  {name:<40s} {dict(sorted(r.status_counts.items()))}")

    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:5056")
    p.add_argument("--project-id", default=None)
    p.add_argument("--concurrency", type=int, default=50)
    p.add_argument("--duration", type=int, default=30)
    args = p.parse_args()
    asyncio.run(run_load_test(args.url, args.project_id, args.concurrency, args.duration))


if __name__ == "__main__":
    sys.exit(main() or 0)
