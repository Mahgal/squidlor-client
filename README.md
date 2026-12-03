# squidlor-client

Python client for the [Squidlor Aggregator REST API](https://docs.squidlor.com/api) — live on-chain oracle medians, per-source breakdowns, recorded history, realtime off-chain prices, and the permanent daily price book.

- **Keyless-first.** Every endpoint works without a key (anonymous tier: 30 requests/minute per IP, 30 days of history). An optional API key raises the limits.
- **Standard library only.** No dependencies; runs on Python 3.9+.
- **Exact decimals.** Medians come back as decimal strings; `feed_value_decimal()` returns a `Decimal`, never a float.
- **Honest errors.** A `503` (aggregate unavailable) raises `UnavailableError` instead of returning a missing value you might mistake for zero. `429` responses are retried with the server's `Retry-After` guidance.

## Install

```bash
pip install squidlor-client
```

From source (clone or download this repository, then):

```bash
cd squidlor-client
pip install .
```

## Quickstart

```python
from squidlor_client import SquidlorClient

client = SquidlorClient()  # no key needed

feeds = client.list_feeds("arc")
for feed in feeds["feeds"]:
    print(feed["pair"], feed.get("median"), f"{feed['healthyCount']}/{feed['totalSources']}")

print(client.feed_value_decimal("arc", "BTC/USD"))  # Decimal('63460.28')
```

Run the bundled example against the live API:

```bash
python examples/quickstart.py
python examples/live_smoke.py   # one call per endpoint family, PASS/FAIL each
```

Command line:

```bash
python -m squidlor_client feeds
python -m squidlor_client value BTC/USD
python -m squidlor_client price BTC
python -m squidlor_client daily NVDA 2026-08-27
```

## API keys (optional)

Get a key at [build.squidlor.com](https://build.squidlor.com), then:

```python
client = SquidlorClient(api_key="sq_live_...")
# or set the SQUIDLOR_API_KEY environment variable
```

Check `client.rate_limit` after any call to confirm the tier your request was served at (`anon`, `free`, `pro`, `institutional`).

## Endpoints covered

| Method | Endpoint | Notes |
| --- | --- | --- |
| `service_info()` | `GET /` | endpoint index, chains, limits |
| `health()` / `metering_health()` | `GET /health`, `/health/metering` | liveness, metering diagnostics |
| `list_feeds(chain)` | `GET /v1/{chain}/feeds` | every feed with live median + source health |
| `get_feed(chain, pair)` | `GET /v1/{chain}/feeds/{pair}` | full state incl. per-source breakdown |
| `feed_value(chain, pair)` | `GET /v1/{chain}/feeds/{pair}/value` | just the number; 503 when unavailable |
| `constituents(chain, pair)` | `GET /v1/{chain}/feeds/{pair}/constituents` | USD equity pairs only |
| `history(...)` | `GET /v1/{chain}/feeds/{pair}/history` | sampled medians; `interval` downsamples |
| `ohlc(...)` | `GET /v1/{chain}/feeds/{pair}/ohlc` | candles over recorded samples |
| `audit(...)` | `GET /v1/{chain}/feeds/{pair}/audit` | per-source rounds, deviations, staleness |
| `providers(...)` / `provider(...)` | `GET /v1/{chain}/providers[/{provider}]` | source scorecards |
| `at(...)` / `at_proof(...)` | `GET /v1/{chain}/feeds/{pair}/at[/proof]` | nearest observation; Merkle proof |
| `randomness(chain)` | `GET /v1/{chain}/randomness` | 404 unless configured for the chain |
| `events(chain)` / `event(chain, id)` | `GET /v1/{chain}/events[/{eventId}]` | event-outcome aggregator |
| `prices(symbols)` / `price(symbol)` | `GET /v1/prices[/{symbol}]` | 1-second off-chain medians |
| `stream_prices(symbols)` | `GET /v1/prices/stream` | SSE generator of `(event, data)` |
| `daily_coverage()` | `GET /v1/daily/coverage` | daily-store coverage and gaps |
| `daily_board(...)` | `GET /v1/daily` | every asset at one 00:00 UTC boundary |
| `daily_series(symbol, ...)` | `GET /v1/daily/{symbol}` | one asset over time, oldest-first |
| `daily_price(symbol, day)` | `GET /v1/daily/{symbol}/{day}` | exact-day read; 404, never substitutes |

Pairs accept `BTC/USD` or `BTC_USD`. Time parameters accept unix seconds, unix milliseconds, ISO-8601 strings, or `datetime` objects.

## Errors

All failures raise `SquidlorApiError` (with `.status`, `.code`, `.message`, `.retry_after_sec`) or a subclass:

- `NotFoundError` (404) — feed/chain not configured; do not retry.
- `RateLimitedError` (429) — back off; retried automatically up to `max_retries`.
- `UnavailableError` (503) — the aggregate could not be read, or history is not enabled on that instance.
- `InvalidApiKeyError` (401) — key does not exist or was revoked.

A `200` can still carry bad news: check `peekError` and the `healthyCount`/`totalSources` ratio on feed payloads.

## Polling guidance

Responses are cached server-side for 10 seconds. Poll at 10–30 second intervals and use `updatedAt` to detect real change; faster polling returns identical bytes and burns quota. For realtime UI, use `stream_prices()`.

> **Never use this API as the price input to on-chain logic.** It is an HTTP endpoint and can be cached or intercepted. For contracts, read the aggregator directly. This client is for dashboards, bots, analytics, and agents. The realtime `/v1/prices` feed is off-chain and is not the value a contract reads.

## Tests

```bash
python -m unittest discover -s tests -v   # offline, fake transport
python examples/live_smoke.py             # live API, no key needed
```

## License

MIT. Squidlor API documentation: https://docs.squidlor.com/api · OpenAPI spec: https://api.squidlor.com/aggregator/openapi.json
