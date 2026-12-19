"""Estimate a batch from one usage record, without a network connection.

Rates are decimal USD per million tokens. Supply your own rates. The example
rounds each request up to one microdollar before multiplying by request count.
That convention is provider-specific. This is an estimate, never an invoice.
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, ROUND_CEILING, localcontext
from pathlib import Path

MILLION = Decimal("1000000")


def count(value, field):
    if type(value) is not int or not 0 <= value <= 10**12:
        raise ValueError(f"{field} must be a nonnegative integer up to 10^12")
    return value


def split_tokens(record, assume_uncached=False):
    """Read a probe --json report, chat completion or stand-alone usage object."""
    if not isinstance(record, dict):
        raise ValueError("expected a JSON object")
    if isinstance(record.get("stream"), dict):
        record = record["stream"]
        if record.get("ok") is False:
            raise ValueError("the probe did not complete")
    usage = record.get("usage", record)
    if not isinstance(usage, dict):
        raise ValueError("no usage object")
    prompt = count(usage.get("prompt_tokens"), "prompt_tokens")
    output = count(usage.get("completion_tokens"), "completion_tokens")
    details = usage.get("prompt_tokens_details")
    if details is None:
        details = {}
    if not isinstance(details, dict):
        raise ValueError("invalid prompt_tokens_details")
    hits = [count(x, "cached tokens") for x in
            (usage.get("prompt_cache_hit_tokens"), details.get("cached_tokens"))
            if x is not None]
    miss = usage.get("prompt_cache_miss_tokens")
    if miss is not None:
        hits.append(prompt - count(miss, "prompt_cache_miss_tokens"))
    if not hits and not assume_uncached:
        raise ValueError("no cache counters, provide --assume-uncached to model a cold cache")
    if len(set(hits)) > 1:
        raise ValueError("cache counters disagree")
    cached = hits[0] if hits else 0
    if cached < 0 or cached > prompt:
        raise ValueError("cache counts exceed prompt_tokens")
    return prompt - cached, cached, output


def rate(raw):
    try:
        value = Decimal(str(raw))
        if (not value.is_finite() or value < 0 or value > MILLION or
                value.as_tuple().exponent < -12 or len(value.as_tuple().digits) > 19):
            raise ValueError
        return value
    except (ArithmeticError, ValueError):
        raise ValueError("rates must be finite, nonnegative USD per million, up to 12 decimal places") from None


def estimate(record, rates, requests=1, assume_uncached=False):
    if not count(requests, "requests"):
        raise ValueError("requests must be positive")
    tokens = split_tokens(record, assume_uncached)
    if len(rates) != len(tokens):
        raise ValueError("supply three rates for uncached input, cached input and output")
    with localcontext() as context:
        context.prec = 60
        # tokens * USD per million = microdollars. Round the sum once per request.
        exact = sum(n * rate(r) for n, r in zip(tokens, rates))
        each = exact.to_integral_value(rounding=ROUND_CEILING)
        return {
            "uncached_input": tokens[0], "cached_input": tokens[1], "output": tokens[2],
            "requests": requests, "usd_per_request": format(each / MILLION, ".6f"),
            "usd_total": format(each * requests / MILLION, ".6f"),
        }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="local JSON file, or - for stdin")
    parser.add_argument("--rates", required=True, nargs=3, metavar=("UNCACHED", "CACHED", "OUTPUT"))
    parser.add_argument("--requests", type=int, default=1)
    parser.add_argument("--assume-uncached", action="store_true")
    args = parser.parse_args(argv)
    try:
        raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8-sig")
        result = estimate(json.loads(raw), args.rates, args.requests, args.assume_uncached)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        parser.error("cannot read a local UTF-8 JSON object")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
