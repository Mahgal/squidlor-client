"""Python client for the Squidlor Aggregator REST API."""

from .client import (
    DEFAULT_BASE_URL,
    InvalidApiKeyError,
    NotFoundError,
    RateLimitedError,
    SquidlorApiError,
    SquidlorClient,
    UnavailableError,
    format_pair,
    parse_sse_lines,
)

__version__ = "0.1.0"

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
    "__version__",
]
