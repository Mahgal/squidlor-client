"""Live smoke test against the production Squidlor API (no key needed).

Exercises one call per endpoint family and prints a PASS/FAIL line each.
Anonymous limit is 30 requests/minute per IP; this script stays well
under it. Exit code 0 means every check passed.

Run:  python examples/live_smoke.py
"""

import sys
import time

from squidlor_client import SquidlorApiError, SquidlorClient


def check(name, fn):
    try:
        result = fn()
        print(f"PASS {name}")
        return result
    except SquidlorApiError as exc:
        print(f"FAIL {name}: {exc}")
        return None
    except Exception as exc:  # network-level failure
        print(f"FAIL {name}: {type(exc).__name__}: {exc}")
        return None


def main() -> int:
    client = SquidlorClient()
    failures = 0

    def run(name, fn):
        nonlocal failures
        result = check(name, fn)
        if result is None:
            failures += 1
        time.sleep(0.3)
        return result

    run("health", client.health)
    feeds = run("list_feeds(arc)", lambda: client.list_feeds("arc"))
    pair = "BTC/USD"
    if feeds and feeds.get("feeds"):
        pair = feeds["feeds"][0]["pair"]

    run(f"feed_value({pair})", lambda: client.feed_value("arc", pair))
    run(f"get_feed({pair})", lambda: client.get_feed("arc", pair))
    run(f"history({pair})", lambda: client.history("arc", pair, interval="1h", limit=3))
    run(f"ohlc({pair})", lambda: client.ohlc("arc", pair, limit=3))
    run(f"audit({pair})", lambda: client.audit("arc", pair, limit=3))
    run("prices(BTC)", lambda: client.price("BTC"))
    run("daily_coverage", client.daily_coverage)
    run("daily_board", lambda: client.daily_board(symbols=["BTC"], limit=5))
    run("daily_series(BTC)", lambda: client.daily_series("BTC", asset_class="crypto", limit=3))

    print(f"\nrate limit after smoke: {client.rate_limit}")
    print("ALL PASS" if failures == 0 else f"{failures} FAILURES")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
