"""Reliability policy for the AI gateway."""

from __future__ import annotations

import random
import threading
import time


CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",
    "max_attempts": 2,
    "request_timeout_s": 1.5,
    "max_inflight": 11,
    "tenant_rate_per_s": 9.0,
    "tenant_burst": 16,
    "breaker_failure_threshold": 6,
    "breaker_reset_s": 2.0,
}


def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Use full jitter and respect a provider-specified minimum wait."""
    ceiling = 0.025 * 2 ** min(max(attempt - 1, 0), 3)
    return max(retry_after_s or 0.0, rng.uniform(0.0, ceiling))


def is_retryable(status: int) -> bool:
    """Retry transient server errors within the per-model attempt budget."""
    return status in (500, 502, 503, 504)


class CircuitBreaker:
    """Open after consecutive failures and allow one recovery probe."""

    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s
        self.state = "closed"
        self.failures = 0
        self.reopen_at = 0.0
        self.generation = 0
        self.caller = threading.local()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            if self.state == "half-open":
                return False
            if self.state == "open":
                if now() < self.reopen_at:
                    return False
                self.state = "half-open"
            self.caller.generation = self.generation
            return True

    def record(self, success: bool) -> None:
        with self.lock:
            # A call admitted before the breaker opened cannot resolve a newer probe.
            if getattr(self.caller, "generation", None) != self.generation:
                return
            if success:
                if self.state == "half-open":
                    self.generation += 1
                self.state = "closed"
                self.failures = 0
                return

            self.failures += 1
            if self.state == "half-open" or self.failures >= self.failure_threshold:
                self.state = "open"
                self.reopen_at = now() + self.reset_s
                self.generation += 1


class TokenBucket:
    """Refill one tenant's allowance atomically using a monotonic clock."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = rate_per_s
        self.burst = burst
        self.tokens = float(burst)
        self.updated_at = now()
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            current = now()
            self.tokens = min(self.burst, self.tokens + (current - self.updated_at) * self.rate_per_s)
            self.updated_at = current
            if self.tokens < 1:
                return False
            self.tokens -= 1
            return True


def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Bound queue growth by rejecting requests at the gateway concurrency cap."""
    return inflight >= CONFIG["max_inflight"]


def now() -> float:
    return time.monotonic()
