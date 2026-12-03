"""Python client for the Squidlor Aggregator REST API.

The API is a read-only JSON layer over Squidlor's on-chain price
aggregators. It works without a key (anonymous tier: 30 requests/minute
per IP, 30 days of history lookback); an optional API key raises the
limits. See https://docs.squidlor.com/api for the full reference and
https://api.squidlor.com/aggregator/openapi.json for the machine-readable
spec this client was written against.

Only the Python standard library is used, so the client runs anywhere
Python 3.9+ runs.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Tuple, Union

__all__ = [
    "SquidlorClient",
    "SquidlorApiError",
    "NotFoundError",
    "RateLimitedError",
    "UnavailableError",
    "InvalidApiKeyError",
    "DEFAULT_BASE_URL",
    "format_pair",
    "parse_sse_lines",
]

DEFAULT_BASE_URL = "https://api.squidlor.com/aggregator"
_USER_AGENT = "squidlor-client/0.1.0 (+https://docs.squidlor.com/api)"

TimeLike = Union[int, float, str, datetime]
Transport = Callable[[str, Dict[str, str], float], Tuple[int, Dict[str, str], bytes]]


class SquidlorApiError(Exception):
    """An error response from the Squidlor API.

    Carries the HTTP ``status``, the machine-readable ``code`` when the
    body provides one, the server ``message``, and ``retry_after_sec``
    for 429 responses.
    """

    def __init__(
        self,
        status: int,
        message: str,
        code: Optional[str] = None,
        retry_after_sec: Optional[float] = None,
    ) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message
        self.code = code
        self.retry_after_sec = retry_after_sec


class NotFoundError(SquidlorApiError):
    """404: feed, event, or chain not configured. Retrying will not help."""


class RateLimitedError(SquidlorApiError):
    """429: over the per-minute allowance. Back off for retry_after_sec."""


class UnavailableError(SquidlorApiError):
    """503: aggregate unavailable (peek reverted) or history not enabled."""


class InvalidApiKeyError(SquidlorApiError):
    """401: the API key does not exist or was revoked."""


_ERROR_TYPES = {
    401: InvalidApiKeyError,
    404: NotFoundError,
    429: RateLimitedError,
    503: UnavailableError,
}

_RETRYABLE = {429, 500, 503}


def format_pair(pair: str) -> str:
    """Normalize a pair for use in a URL path: ``BTC/USD`` -> ``BTC_USD``."""
    return pair.strip().replace("/", "_").upper()


def _format_time(value: TimeLike) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(value)


def _urllib_transport(url: str, headers: Dict[str, str], timeout: float) -> Tuple[int, Dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()) if exc.headers else {}, exc.read()


def parse_sse_lines(lines: Iterable[str]) -> Iterator[Tuple[str, Any]]:
    """Parse Server-Sent Events lines into ``(event, data)`` pairs.

    ``data`` is JSON-decoded when possible, otherwise the raw string.
    """
    event = "message"
    data_lines: List[str] = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if line == "":
            if data_lines:
                payload = "\n".join(data_lines)
                try:
                    yield event, json.loads(payload)
                except ValueError:
                    yield event, payload
            event = "message"
            data_lines = []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[len("event:"):].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:"):].lstrip())
    if data_lines:
        payload = "\n".join(data_lines)
        try:
            yield event, json.loads(payload)
        except ValueError:
            yield event, payload


class SquidlorClient:
    """Synchronous client for the Squidlor Aggregator REST API.

    >>> client = SquidlorClient()
    >>> client.feed_value("arc", "BTC/USD")["value"]  # doctest: +SKIP
    '63460.28'

    ``api_key`` is optional; when omitted, ``SQUIDLOR_API_KEY`` from the
    environment is used if set. Keys look like ``sq_live_...`` and are
    sent as ``Authorization: Bearer ...``.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        api_key: Optional[str] = None,
        timeout: float = 10.0,
        max_retries: int = 2,
        transport: Optional[Transport] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("SQUIDLOR_API_KEY")
        self.timeout = timeout
        self.max_retries = max_retries
        self._transport = transport or _urllib_transport
        self.last_headers: Dict[str, str] = {}

    # ------------------------------------------------------------------
    # plumbing
    # ------------------------------------------------------------------
    def _headers(self, accept: str = "application/json") -> Dict[str, str]:
        headers = {"Accept": accept, "User-Agent": _USER_AGENT}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        query = ""
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                query = "?" + urllib.parse.urlencode(clean)
        url = f"{self.base_url}{path}{query}"

        attempt = 0
        while True:
            status, headers, body = self._transport(url, self._headers(), self.timeout)
            self.last_headers = {k.lower(): v for k, v in headers.items()}
            if status == 200:
                return json.loads(body.decode("utf-8")) if body else {}
            error = self._make_error(status, body)
            if status in _RETRYABLE and attempt < self.max_retries:
                delay = error.retry_after_sec
                if delay is None:
                    delay = min(2 ** attempt, 8)
                time.sleep(delay)
                attempt += 1
                continue
            raise error

    def _make_error(self, status: int, body: bytes) -> SquidlorApiError:
        message = f"request failed with status {status}"
        code: Optional[str] = None
        retry_after: Optional[float] = None
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except ValueError:
            payload = {}
        if isinstance(payload, dict):
            if payload.get("message"):
                message = str(payload["message"])
            elif payload.get("error"):
                message = str(payload["error"])
            if payload.get("code"):
                code = str(payload["code"])
            if payload.get("retryAfterSec") is not None:
                retry_after = float(payload["retryAfterSec"])
        if retry_after is None and self.last_headers.get("retry-after"):
            try:
                retry_after = float(self.last_headers["retry-after"])
            except ValueError:
                retry_after = None
        error_type = _ERROR_TYPES.get(status, SquidlorApiError)
        return error_type(status, message, code=code, retry_after_sec=retry_after)

    @property
    def rate_limit(self) -> Dict[str, Optional[str]]:
        """Rate-limit state from the most recent response's headers."""
        return {
            "tier": self.last_headers.get("x-squidlor-tier"),
            "limit": self.last_headers.get("x-ratelimit-limit"),
            "remaining": self.last_headers.get("x-ratelimit-remaining"),
            "reset": self.last_headers.get("x-ratelimit-reset"),
        }

    # ------------------------------------------------------------------
    # meta
    # ------------------------------------------------------------------
    def service_info(self) -> Dict[str, Any]:
        """GET / — endpoint index, supported chains, auth/limit table."""
        return self._get("/")

    def health(self) -> Dict[str, Any]:
        """GET /health — service liveness (not feed health)."""
        return self._get("/health")

    def metering_health(self) -> Dict[str, Any]:
        """GET /health/metering — metering subsystem diagnostics."""
        return self._get("/health/metering")

    # ------------------------------------------------------------------
    # feeds (live on-chain reads)
    # ------------------------------------------------------------------
    def list_feeds(self, chain: str = "arc") -> Dict[str, Any]:
        """GET /v1/{chain}/feeds — summary of every configured feed."""
        return self._get(f"/v1/{chain}/feeds")

    def get_feed(self, chain: str, pair: str) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair} — full state incl. every source."""
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}")

    def feed_value(self, chain: str, pair: str) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair}/value — just the number.

        Raises :class:`UnavailableError` (503) when the aggregate cannot
        be read; never returns a stale or invented price.
        """
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}/value")

    def feed_value_decimal(self, chain: str, pair: str) -> Decimal:
        """The feed median as an exact :class:`~decimal.Decimal`."""
        return Decimal(str(self.feed_value(chain, pair)["value"]))

    def constituents(self, chain: str, pair: str) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair}/constituents — equity-leg quotes.

        USD equity pairs only (e.g. ``NVDA_USD``); crypto pairs return 400.
        """
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}/constituents")

    # ------------------------------------------------------------------
    # history (recorded samples; 503 when the instance has no database)
    # ------------------------------------------------------------------
    def history(
        self,
        chain: str,
        pair: str,
        from_: Optional[TimeLike] = None,
        to: Optional[TimeLike] = None,
        interval: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair}/history — sampled median series."""
        params = {
            "from": _format_time(from_) if from_ is not None else None,
            "to": _format_time(to) if to is not None else None,
            "interval": interval,
            "limit": limit,
        }
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}/history", params)

    def ohlc(
        self,
        chain: str,
        pair: str,
        interval: str = "1h",
        from_: Optional[TimeLike] = None,
        to: Optional[TimeLike] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair}/ohlc — candles over recorded samples."""
        params = {
            "interval": interval,
            "from": _format_time(from_) if from_ is not None else None,
            "to": _format_time(to) if to is not None else None,
            "limit": limit,
        }
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}/ohlc", params)

    def audit(
        self,
        chain: str,
        pair: str,
        from_: Optional[TimeLike] = None,
        to: Optional[TimeLike] = None,
        limit: Optional[int] = None,
        source: Optional[str] = None,
        flagged: bool = False,
    ) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair}/audit — per-source audit trail."""
        params = {
            "from": _format_time(from_) if from_ is not None else None,
            "to": _format_time(to) if to is not None else None,
            "limit": limit,
            "source": source,
            "flagged": "true" if flagged else None,
        }
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}/audit", params)

    # ------------------------------------------------------------------
    # scorecards, point-in-time reads, proofs
    # ------------------------------------------------------------------
    def providers(
        self,
        chain: str,
        from_: Optional[TimeLike] = None,
        to: Optional[TimeLike] = None,
        pair: Optional[str] = None,
    ) -> Dict[str, Any]:
        """GET /v1/{chain}/providers — provider scorecards."""
        params = {
            "from": _format_time(from_) if from_ is not None else None,
            "to": _format_time(to) if to is not None else None,
            "pair": format_pair(pair) if pair else None,
        }
        return self._get(f"/v1/{chain}/providers", params)

    def provider(
        self,
        chain: str,
        provider: str,
        from_: Optional[TimeLike] = None,
        to: Optional[TimeLike] = None,
        pair: Optional[str] = None,
    ) -> Dict[str, Any]:
        """GET /v1/{chain}/providers/{provider} — one provider's scorecard."""
        params = {
            "from": _format_time(from_) if from_ is not None else None,
            "to": _format_time(to) if to is not None else None,
            "pair": format_pair(pair) if pair else None,
        }
        return self._get(f"/v1/{chain}/providers/{urllib.parse.quote(provider, safe='')}", params)

    def at(
        self,
        chain: str,
        pair: str,
        at: TimeLike,
        tolerance: Optional[int] = None,
    ) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair}/at — nearest recorded observation."""
        params = {"timestamp": _format_time(at), "tolerance": tolerance}
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}/at", params)

    def at_proof(
        self,
        chain: str,
        pair: str,
        at: TimeLike,
        tolerance: Optional[int] = None,
    ) -> Dict[str, Any]:
        """GET /v1/{chain}/feeds/{pair}/at/proof — observation + Merkle proof."""
        params = {"timestamp": _format_time(at), "tolerance": tolerance}
        return self._get(f"/v1/{chain}/feeds/{format_pair(pair)}/at/proof", params)

    # ------------------------------------------------------------------
    # randomness & events (404 unless configured for the chain)
    # ------------------------------------------------------------------
    def randomness(self, chain: str, limit: int = 10) -> Dict[str, Any]:
        """GET /v1/{chain}/randomness — randomness contract state."""
        return self._get(f"/v1/{chain}/randomness", {"limit": limit})

    def events(self, chain: str) -> Dict[str, Any]:
        """GET /v1/{chain}/events — registered event-outcome questions."""
        return self._get(f"/v1/{chain}/events")

    def event(self, chain: str, event_id: str) -> Dict[str, Any]:
        """GET /v1/{chain}/events/{eventId} — one event's full state."""
        return self._get(f"/v1/{chain}/events/{event_id}")

    # ------------------------------------------------------------------
    # realtime off-chain prices (NOT the value a contract reads)
    # ------------------------------------------------------------------
    def prices(self, symbols: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        """GET /v1/prices — latest 1-second off-chain medians."""
        params = {"symbols": ",".join(symbols) if symbols else None}
        return self._get("/v1/prices", params)

    def price(self, symbol: str) -> Dict[str, Any]:
        """GET /v1/prices/{symbol} — one symbol's realtime median."""
        return self._get(f"/v1/prices/{urllib.parse.quote(symbol.upper(), safe='')}")

    def stream_prices(
        self,
        symbols: Optional[Iterable[str]] = None,
        events: bool = True,
    ) -> Iterator[Tuple[str, Any]]:
        """GET /v1/prices/stream — Server-Sent Events price stream.

        Yields ``(event, data)`` pairs: one ``snapshot`` on connect, then
        a ``tick`` per symbol per second, plus ``event`` frames for
        deviations/staleness unless ``events=False``. At most 5 concurrent
        streams per caller; filter with ``symbols``.
        """
        params: Dict[str, Any] = {}
        if symbols:
            params["symbols"] = ",".join(symbols)
        if not events:
            params["events"] = "false"
        query = ("?" + urllib.parse.urlencode(params)) if params else ""
        url = f"{self.base_url}/v1/prices/stream{query}"
        request = urllib.request.Request(url, headers=self._headers("text/event-stream"), method="GET")
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            self.last_headers = {k.lower(): v for k, v in response.headers.items()}
            yield from parse_sse_lines(line.decode("utf-8") for line in response)

    # ------------------------------------------------------------------
    # daily price book (permanent 00:00 UTC record)
    # ------------------------------------------------------------------
    def daily_coverage(self) -> Dict[str, Any]:
        """GET /v1/daily/coverage — what the daily store holds, incl. gaps."""
        return self._get("/v1/daily/coverage")

    def daily_board(
        self,
        day: Optional[TimeLike] = None,
        asset_class: Optional[str] = None,
        chain: Optional[str] = None,
        symbols: Optional[Iterable[str]] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """GET /v1/daily — every asset at one 00:00 UTC boundary."""
        params = {
            "day": _format_time(day) if day is not None else None,
            "class": asset_class,
            "chain": chain,
            "symbols": ",".join(symbols) if symbols else None,
            "limit": limit,
        }
        return self._get("/v1/daily", params)

    def daily_series(
        self,
        symbol: str,
        asset_class: Optional[str] = None,
        chain: Optional[str] = None,
        from_: Optional[TimeLike] = None,
        to: Optional[TimeLike] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """GET /v1/daily/{symbol} — daily series for one asset, oldest-first."""
        params = {
            "class": asset_class,
            "chain": chain,
            "from": _format_time(from_) if from_ is not None else None,
            "to": _format_time(to) if to is not None else None,
            "limit": limit,
        }
        return self._get(f"/v1/daily/{format_pair(symbol)}", params)

    def daily_price(
        self,
        symbol: str,
        day: TimeLike,
        asset_class: Optional[str] = None,
        chain: Optional[str] = None,
    ) -> Dict[str, Any]:
        """GET /v1/daily/{symbol}/{day} — exact-day settlement read (404 if absent)."""
        params = {"class": asset_class, "chain": chain}
        day_str = day.strftime("%Y-%m-%d") if isinstance(day, datetime) else str(day)
        return self._get(f"/v1/daily/{format_pair(symbol)}/{day_str}", params)
