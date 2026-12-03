"""Command-line interface: ``python -m squidlor_client <command> ...``."""

from __future__ import annotations

import argparse
import json
import sys

from .client import SquidlorApiError, SquidlorClient


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="squidlor-client", description="Query the Squidlor Aggregator REST API.")
    parser.add_argument("--chain", default="arc", help="chain slug or numeric chain id (default: arc)")
    parser.add_argument("--base-url", default=None, help="API root (default: https://api.squidlor.com/aggregator)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("health", help="service liveness")
    sub.add_parser("feeds", help="list every feed on the chain")

    value = sub.add_parser("value", help="latest median for one pair")
    value.add_argument("pair", help="e.g. BTC/USD")

    feed = sub.add_parser("feed", help="full state of one feed")
    feed.add_argument("pair", help="e.g. BTC/USD")

    history = sub.add_parser("history", help="sampled median history")
    history.add_argument("pair", help="e.g. BTC/USD")
    history.add_argument("--interval", default=None, help="1m, 5m, 15m, 1h, 4h or 1d")
    history.add_argument("--limit", type=int, default=None)

    price = sub.add_parser("price", help="realtime off-chain median for one symbol")
    price.add_argument("symbol", help="e.g. BTC")

    daily = sub.add_parser("daily", help="daily 00:00 UTC price for one asset and day")
    daily.add_argument("symbol", help="e.g. BTC or NVDA")
    daily.add_argument("day", help="YYYY-MM-DD")

    args = parser.parse_args(argv)
    client = SquidlorClient(base_url=args.base_url) if args.base_url else SquidlorClient()

    try:
        if args.command == "health":
            result = client.health()
        elif args.command == "feeds":
            result = client.list_feeds(args.chain)
        elif args.command == "value":
            result = client.feed_value(args.chain, args.pair)
        elif args.command == "feed":
            result = client.get_feed(args.chain, args.pair)
        elif args.command == "history":
            result = client.history(args.chain, args.pair, interval=args.interval, limit=args.limit)
        elif args.command == "price":
            result = client.price(args.symbol)
        elif args.command == "daily":
            result = client.daily_price(args.symbol, args.day)
        else:  # pragma: no cover - argparse enforces the choices
            parser.error(f"unknown command {args.command}")
            return 2
    except SquidlorApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
