"""Offline unit tests using a fake transport (no network, no mock server).

Live verification against the real API lives in examples/live_smoke.py.
"""

import json
import unittest
from decimal import Decimal

from squidlor_client import (
    NotFoundError,
    RateLimitedError,
    SquidlorClient,
    UnavailableError,
    format_pair,
    parse_sse_lines,
)


def make_transport(responses):
    """Build a transport returning queued (status, headers, payload) tuples."""
    calls = []
    queue = list(responses)

    def transport(url, headers, timeout):
        calls.append((url, headers))
        status, resp_headers, payload = queue.pop(0)
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, resp_headers, body

    return transport, calls


class TestFormatting(unittest.TestCase):
    def test_format_pair(self):
        self.assertEqual(format_pair("BTC/USD"), "BTC_USD")
        self.assertEqual(format_pair("nvda_usd"), "NVDA_USD")

    def test_parse_sse_lines(self):
        lines = [
            "retry: 2000",
            "",
            "event: snapshot",
            'data: {"prices": [{"symbol": "BTC", "price": 1.5}]}',
            "",
            "event: tick",
            'data: {"symbol": "BTC", "price": 1.6}',
            "",
        ]
        events = list(parse_sse_lines(lines))
        self.assertEqual(events[0][0], "snapshot")
        self.assertEqual(events[0][1]["prices"][0]["symbol"], "BTC")
        self.assertEqual(events[1], ("tick", {"symbol": "BTC", "price": 1.6}))


class TestRequests(unittest.TestCase):
    def test_feed_value_url_and_decimal(self):
        transport, calls = make_transport([
            (200, {"X-Squidlor-Tier": "anon"}, {"pair": "BTC/USD", "value": "63460.28"}),
        ])
        client = SquidlorClient(transport=transport)
        self.assertEqual(client.feed_value_decimal("arc", "BTC/USD"), Decimal("63460.28"))
        self.assertEqual(
            calls[0][0],
            "https://api.squidlor.com/aggregator/v1/arc/feeds/BTC_USD/value",
        )
        self.assertEqual(client.rate_limit["tier"], "anon")

    def test_api_key_header(self):
        transport, calls = make_transport([(200, {}, {"status": "ok"})])
        client = SquidlorClient(api_key="sq_live_test", transport=transport)
        client.health()
        self.assertEqual(calls[0][1]["Authorization"], "Bearer sq_live_test")

    def test_history_params_skip_none(self):
        transport, calls = make_transport([(200, {}, {"points": []})])
        client = SquidlorClient(transport=transport)
        client.history("arc", "BTC/USD", interval="1h", limit=5)
        self.assertIn("interval=1h", calls[0][0])
        self.assertIn("limit=5", calls[0][0])
        self.assertNotIn("from=", calls[0][0])

    def test_daily_price_path(self):
        transport, calls = make_transport([(200, {}, {"price": {}})])
        client = SquidlorClient(transport=transport)
        client.daily_price("NVDA", "2026-08-27")
        self.assertTrue(calls[0][0].endswith("/v1/daily/NVDA/2026-08-27"))


class TestErrors(unittest.TestCase):
    def test_not_found_not_retried(self):
        transport, calls = make_transport([
            (404, {}, {"message": "chain not supported: base"}),
        ])
        client = SquidlorClient(transport=transport, max_retries=3)
        with self.assertRaises(NotFoundError):
            client.list_feeds("base")
        self.assertEqual(len(calls), 1)

    def test_unavailable_raises(self):
        transport, _ = make_transport([
            (503, {}, {"message": "execution reverted: NotEnoughHealthySources()"}),
        ])
        client = SquidlorClient(transport=transport, max_retries=0)
        with self.assertRaises(UnavailableError):
            client.feed_value("arc", "BTC/USD")

    def test_rate_limited_retries_then_succeeds(self):
        transport, calls = make_transport([
            (429, {}, {"message": "slow down", "code": "RATE_LIMITED", "retryAfterSec": 0}),
            (200, {}, {"status": "ok"}),
        ])
        client = SquidlorClient(transport=transport, max_retries=2)
        self.assertEqual(client.health(), {"status": "ok"})
        self.assertEqual(len(calls), 2)

    def test_rate_limited_exhausted(self):
        transport, _ = make_transport([
            (429, {}, {"message": "slow down", "code": "RATE_LIMITED", "retryAfterSec": 0}),
        ])
        client = SquidlorClient(transport=transport, max_retries=0)
        with self.assertRaises(RateLimitedError) as ctx:
            client.health()
        self.assertEqual(ctx.exception.code, "RATE_LIMITED")
        self.assertEqual(ctx.exception.retry_after_sec, 0.0)


if __name__ == "__main__":
    unittest.main()
