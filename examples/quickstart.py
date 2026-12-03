"""Quickstart: read live Squidlor prices with no API key.

Run:  python examples/quickstart.py
"""

from squidlor_client import SquidlorClient


def main() -> None:
    client = SquidlorClient()  # keyless; set SQUIDLOR_API_KEY to raise limits

    print("health:", client.health())

    feeds = client.list_feeds("arc")
    print(f"\n{feeds['count']} feeds on arc (cachedAt {feeds.get('cachedAt')}):")
    for feed in feeds["feeds"]:
        median = feed.get("median", f"unavailable ({feed.get('peekError')})")
        print(
            f"  {feed['pair']:<12} {median:>14}  "
            f"sources {feed.get('healthyCount', 0)}/{feed.get('totalSources', 0)}"
        )

    print("\nBTC/USD exact decimal:", client.feed_value_decimal("arc", "BTC/USD"))
    print("rate limit:", client.rate_limit)


if __name__ == "__main__":
    main()
