"""No live HTTP, vendor SDK, account or API key required."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from estimate import estimate, main, split_tokens  # noqa: E402

RATES = ["0.25", "0.006", "1.45"]
BASE = {"prompt_tokens": 1000, "completion_tokens": 200}
FIXTURE = ROOT / "examples" / "usage.json"


class EstimateTest(unittest.TestCase):
    def test_readme(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            main([str(FIXTURE), "--requests", "1000", "--rates", *RATES])
        self.assertEqual(json.loads(buf.getvalue()), {
            "uncached_input": 200, "cached_input": 800, "output": 200,
            "requests": 1000, "usd_per_request": "0.000345", "usd_total": "0.345000",
        })

    def test_cached_spellings_are_aliases(self):
        u = dict(BASE, prompt_tokens_details={"cached_tokens": 800})
        for sample in (u, {"usage": u}, {"stream": {"ok": True, "usage": u}},
                       dict(u, prompt_cache_hit_tokens=800), dict(BASE, prompt_cache_miss_tokens=200)):
            self.assertEqual(split_tokens(sample), (200, 800, 200))

    def test_explicit_zero_is_data(self):
        self.assertEqual(split_tokens(dict(BASE, prompt_cache_hit_tokens=0)), (1000, 0, 200))
        self.assertEqual(split_tokens(dict(BASE, prompt_cache_hit_tokens=1000)), (0, 1000, 200))

    def test_missing_cache_information_is_not_zero(self):
        with self.assertRaises(ValueError):
            split_tokens(BASE)
        self.assertEqual(estimate(BASE, RATES, 1000, True)["usd_total"], "0.540000")

    def test_contradictory_or_impossible_cache_values(self):
        for sample in (dict(BASE, prompt_cache_hit_tokens=250, prompt_cache_miss_tokens=800),
                       dict(BASE, prompt_cache_hit_tokens=1, prompt_tokens_details={"cached_tokens": 0}),
                       dict(BASE, prompt_cache_hit_tokens=1001),
                       dict(BASE, prompt_cache_miss_tokens=1200),
                       dict(BASE, prompt_tokens_details=[])):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                split_tokens(sample, True)

    def test_malformed_input(self):
        for sample in (None, {}, [], {"usage": None}, {"stream": {"ok": False, "usage": BASE}},
                       dict(BASE, completion_tokens=True), dict(BASE, prompt_tokens=-1),
                       dict(BASE, prompt_cache_hit_tokens=0.2)):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                split_tokens(sample, True)

    def test_per_request_ceiling(self):
        one = {"prompt_tokens": 1, "completion_tokens": 0, "prompt_cache_hit_tokens": 0}
        self.assertEqual(estimate(one, RATES, 3)["usd_total"], "0.000003")

    def test_multiply_after_adding_components(self):
        one = {"prompt_tokens": 2, "completion_tokens": 1, "prompt_cache_hit_tokens": 1}
        self.assertEqual(estimate(one, RATES, 3)["usd_total"], "0.000006")

    def test_invalid_rate_or_count(self):
        for value in ("", "NaN", "Infinity", "?", "-0.1", "-Infinity", "1e9999"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                estimate(BASE, [value, "0", "0"], assume_uncached=True)
        for amount in (0, -1, True, 0.1):
            with self.assertRaises(ValueError):
                estimate(BASE, RATES, amount, True)


if __name__ == "__main__":
    unittest.main()
