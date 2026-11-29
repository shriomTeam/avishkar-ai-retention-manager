"""Shared HTTP plumbing for every ApiPoller: rate limiting, retries with backoff, clear errors.

A new platform builds one RateLimitedClient and only writes the endpoint calls and the mapping.
"""

import logging
import threading
import time

import httpx

log = logging.getLogger(__name__)


class ConnectorError(Exception):
    """A platform call failed in a way the user should see (bad key, bad center, platform down)."""


class AuthRejected(ConnectorError):
    pass


class RateLimiter:
    """Spaces calls evenly: `per_minute` calls a minute across threads."""

    def __init__(self, per_minute: int):
        self.interval = 60.0 / max(per_minute, 1)
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = max(self._next - now, 0)
            self._next = max(now, self._next) + self.interval
        if delay:
            time.sleep(delay)


class RateLimitedClient:
    """httpx client with a rate limit and retries on 429, 5xx and network errors."""

    def __init__(self, base_url: str, headers: dict[str, str], per_minute: int, *, name: str,
                 timeout: float = 30, attempts: int = 5, error: type[ConnectorError] = ConnectorError):
        self._http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)
        self._limiter = RateLimiter(per_minute)
        self._name = name
        self._attempts = attempts
        self._error = error

    def close(self) -> None:
        self._http.close()

    def request(self, method: str, path: str, *, params: dict | None = None, json: dict | None = None):
        for attempt in range(self._attempts):
            self._limiter.wait()
            try:
                r = self._http.request(method, path, params=params, json=json)
            except httpx.TransportError as exc:
                if attempt == self._attempts - 1:
                    raise self._error(f"network error calling {self._name}: {exc}") from exc
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                try:
                    wait = float(r.headers.get("Retry-After", 2 ** attempt))
                except ValueError:
                    wait = 2 ** attempt
                log.warning("%s %s returned %s, retry in %.0fs", self._name, path.split("?")[0], r.status_code, wait)
                time.sleep(min(wait, 60))
                continue
            if r.status_code in (401, 403):
                raise self._error(f"{self._name} rejected the API key")
            if r.status_code >= 400:
                raise self._error(f"{self._name} error {r.status_code} on {path}")
            return r.json() if r.content else None
        raise self._error(f"{self._name} kept failing on {path}")

    def get(self, path: str, params: dict | None = None):
        return self.request("GET", path, params=params)

    def post(self, path: str, json: dict | None = None, params: dict | None = None):
        return self.request("POST", path, params=params, json=json)
