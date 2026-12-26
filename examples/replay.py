"""Recompute the published Modelry examples using the offline estimator.

Python 3.9+. Reads one local JSON file. Does not follow URLs or use an API key.
"""
import argparse
import json
import sys
from decimal import Decimal, localcontext
from pathlib import Path

if __package__:
    from .estimate import MILLION, count, estimate
else:
    from estimate import MILLION, count, estimate

DEFAULT = Path(__file__).with_name("modelry-usage.json")
MODELS = ("deepseek-chat-lite", "deepseek-chat", "deepseek-reasoner")
PERIODS = ("off_peak", "peak")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def prices(row, rates):
    """Use the published rate units. Verify both totals for one cost row."""
    tokens = row["tokens_per_request"]
    prompt = count(tokens["prompt_tokens"], "prompt_tokens")
    hits = count(tokens["cached_tokens"], "cached_tokens")
    misses = count(tokens["uncached_tokens"], "uncached_tokens")
    require(prompt == hits + misses, "cache split disagrees with prompt_tokens")
    record = {
        "prompt_tokens": prompt,
        "prompt_cache_hit_tokens": hits,
        "completion_tokens": tokens["completion_tokens"],
    }
    values = []
    for period in PERIODS:
        tariff = rates[row["model"]][period]
        unit_rates = [Decimal(count(tariff[key], key)) / MILLION
                      for key in ("in", "cached", "out")]
        total = estimate(record, unit_rates, requests=row["calls"])["usd_total"]
        expected = row["totals_usd"]["all_" + period]
        require(type(expected) in (int, Decimal) and Decimal(total) == expected,
                "calculated total differs from the snapshot")
        values.append(total)
    return tuple(values)


def replay(data):
    """Verify this version of the sample format without requesting any URL."""
    require(type(data["schema_version"]) is int and data["schema_version"] == 1,
            "unsupported sample version")
    require(data["source"] == "https://tokenaimodels.com", "unexpected file source")
    entries = data["micro_usd_per_million_tokens"]
    rates = {r["model"]: r for r in entries}
    require(len(entries) == 3 and set(rates) == set(MODELS), "expected three tariffs")

    work = data["same_workload"]["rows"]
    require(len(work) == 3 and {r["model"] for r in work} == set(MODELS),
            "expected one workload per model")
    require(all((r["calls"], r["tokens_per_request"]) ==
                (work[0]["calls"], work[0]["tokens_per_request"]) for r in work),
            "workloads differ")
    cases = [("workload", r) for r in work]

    # These are observations, not a guarantee of deterministic model output.
    finish = data["completed_or_truncated"]
    obs = finish["observations"]
    costs = finish["reasoner_costs"]
    observed = {(x["model"], x["finish_reason"]): x for x in obs}
    reasoner = "deepseek-reasoner"
    require(len(obs) == 3 and set(observed) == {
        ("deepseek-chat-lite", "stop"), (reasoner, "length"), (reasoner, "stop")
    }, "incomplete observations")
    require(len(costs) == 2 and {r["finish_reason"] for r in costs} == {"length", "stop"},
            "expected both Reasoner outcomes")
    for item in obs:
        tokens = count(item["completion_tokens"], "completion_tokens")
        require(tokens <= count(item["max_tokens"], "max_tokens"), "output exceeds limit")
        require(item["content"] == ("" if item["finish_reason"] == "length" else "PONG"),
                "unexpected example content")
    for row in costs:
        why = row["finish_reason"]
        require(row["model"] == reasoner and row["calls"] == 1 and
                row["tokens_per_request"]["completion_tokens"] ==
                observed[(reasoner, why)]["completion_tokens"],
                "cost row disagrees with observation")
        cases.append((why, row))

    cache = data["cache"]
    require(cache["model"] == "deepseek-chat" and cache["calls"] == 1 and
            0 < cache["tokens_per_request"]["cached_tokens"] <
            cache["tokens_per_request"]["prompt_tokens"], "expected a partial cache hit")
    cases.append(("cache", cache))
    with localcontext() as context:
        context.prec = 60
        return [(name, row["model"], row["calls"], *prices(row, rates))
                for name, row in cases]


def load(path):
    with path.open("rb") as handle:
        raw = handle.read(1_048_577)
    require(len(raw) <= 1_048_576, "sample too large")
    return json.loads(raw, parse_float=Decimal)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path, nargs="?", default=DEFAULT,
                        help="Local file in the Modelry usage-examples.json format")
    args = parser.parse_args(argv)
    try:
        rows = replay(load(args.sample))
    except (OSError, ValueError, ArithmeticError, KeyError, TypeError, RecursionError):
        print("Cannot verify sample. Check the format, counts, rates and totals.",
              file=sys.stderr)
        return 1
    print("Case       Model                  Calls  Off-peak USD   Peak USD")
    for name, model, calls, off, peak in rows:
        print(f"{name:<10} {model:<22} {calls:>5} {off:>13} {peak:>10}")
    print("Verified 12 example totals. No requests sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
