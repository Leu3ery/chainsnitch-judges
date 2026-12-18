"""SHA-256 read-through HTTP JSON cache with bounded concurrency and 429 backoff."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx


class UpstreamError(RuntimeError):
    """Raised when an upstream explorer/API request fails after retries."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class CachedResponse:
    url: str
    fetched_at: str
    sha256: str
    data: Any
    from_cache: bool = False

    def to_source_dict(self) -> dict[str, str]:
        return {
            "url": self.url,
            "fetched_at": self.fetched_at,
            "sha256": self.sha256,
        }


class CachedHttpClient:
    """Async HTTP JSON fetcher with disk read-through cache, concurrency limit, and retries."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        timeout: float = 15.0,
        max_concurrency: int = 4,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.max_retries = max_retries
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._external_client = client is not None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
            headers={"User-Agent": "ChainSnitch/1.0"},
        )

    async def aclose(self) -> None:
        if not self._external_client:
            await self._client.aclose()

    def _cache_path(self, url: str) -> Path:
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, url: str) -> CachedResponse | None:
        path = self._cache_path(url)
        if not path.exists():
            return None
        try:
            wrapper = json.loads(path.read_text(encoding="utf-8"))
            if wrapper.get("url") != url:
                return None
            return CachedResponse(
                url=url,
                fetched_at=wrapper["fetched_at"],
                sha256=wrapper["sha256"],
                data=wrapper["data"],
                from_cache=True,
            )
        except (OSError, KeyError, ValueError):
            return None

    def _write_cache(self, resp: CachedResponse) -> None:
        path = self._cache_path(resp.url)
        tmp = path.with_suffix(".tmp")
        payload = {
            "url": resp.url,
            "fetched_at": resp.fetched_at,
            "sha256": resp.sha256,
            "data": resp.data,
        }
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    async def get_json(
        self,
        url: str,
        *,
        use_cache: bool = True,
        cache_predicate=None,
    ) -> CachedResponse:
        if use_cache:
            cached = self._read_cache(url)
            if cached is not None:
                return cached

        last_err: Exception | None = None
        async with self._semaphore:
            for attempt in range(self.max_retries + 1):
                try:
                    response = await self._client.get(url)
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt < self.max_retries:
                            retry_after = response.headers.get("Retry-After")
                            delay = (
                                min(float(retry_after), 5.0)
                                if retry_after and retry_after.replace(".", "", 1).isdigit()
                                else 0.6 * (2**attempt)
                            )
                            await asyncio.sleep(delay)
                            continue
                        raise UpstreamError(
                            f"HTTP {response.status_code} from upstream",
                            status_code=response.status_code,
                        )
                    if response.status_code != 200:
                        raise UpstreamError(
                            f"HTTP {response.status_code} from upstream",
                            status_code=response.status_code,
                        )
                    raw_bytes = response.content
                    try:
                        data = response.json()
                    except ValueError as exc:
                        raise UpstreamError("Upstream returned invalid JSON") from exc

                    # Check rate-limit payload inside 200 OK Etherscan-style envelopes
                    if (
                        isinstance(data, dict)
                        and data.get("status") == "0"
                        and isinstance(data.get("result"), str)
                        and "rate limit" in data["result"].lower()
                    ):
                        if attempt < self.max_retries:
                            await asyncio.sleep(0.8 * (2**attempt))
                            continue
                        raise UpstreamError(f"Upstream rate limit: {data['result']}", status_code=429)

                    result = CachedResponse(
                        url=url,
                        fetched_at=datetime.now(timezone.utc).isoformat(),
                        sha256=hashlib.sha256(raw_bytes).hexdigest(),
                        data=data,
                        from_cache=False,
                    )
                    if use_cache and (cache_predicate is None or cache_predicate(data)):
                        self._write_cache(result)
                    return result
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    last_err = exc
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise UpstreamError(f"Network error contacting upstream: {exc}") from exc
                except UpstreamError:
                    raise

        raise UpstreamError(f"Upstream request failed: {last_err}")
