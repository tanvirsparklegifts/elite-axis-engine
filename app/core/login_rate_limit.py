"""Process-local sliding-window login throttling.

This is an application-layer safety net, not a distributed rate limiter.
Production deployments must also enforce limits at a trusted edge/gateway.
"""
from __future__ import annotations

import hashlib
import threading
import time
from collections import deque


class SlidingWindowLoginLimiter:
    """Apply independent source-IP and account buckets to login attempts."""

    def __init__(
        self,
        *,
        ip_limit: int = 30,
        ip_window_seconds: float = 60,
        account_limit: int = 10,
        account_window_seconds: float = 900,
    ) -> None:
        if min(ip_limit, account_limit) < 1:
            raise ValueError("Rate limits must be positive")
        if min(ip_window_seconds, account_window_seconds) <= 0:
            raise ValueError("Rate-limit windows must be positive")
        self.ip_limit = ip_limit
        self.ip_window_seconds = ip_window_seconds
        self.account_limit = account_limit
        self.account_window_seconds = account_window_seconds
        self._events: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _account_key(email: str) -> str:
        normalized = email.strip().lower().encode("utf-8")
        return hashlib.sha256(normalized).hexdigest()

    def allow(self, source_ip: str, email: str, *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        keys = (
            (("ip", source_ip), self.ip_limit, self.ip_window_seconds),
            (("account", self._account_key(email)), self.account_limit, self.account_window_seconds),
        )
        with self._lock:
            # Expire old entries and discard empty buckets to bound retained state.
            for key, events in list(self._events.items()):
                window = self.ip_window_seconds if key[0] == "ip" else self.account_window_seconds
                while events and current - events[0] >= window:
                    events.popleft()
                if not events:
                    self._events.pop(key, None)

            if any(len(self._events.get(key, ())) >= limit for key, limit, _ in keys):
                return False

            for key, _, _ in keys:
                self._events.setdefault(key, deque()).append(current)
            return True

    def reset(self) -> None:
        """Clear counters; intended for isolated tests and controlled process lifecycle."""
        with self._lock:
            self._events.clear()


login_rate_limiter = SlidingWindowLoginLimiter()
