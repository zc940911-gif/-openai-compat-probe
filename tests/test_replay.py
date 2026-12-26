"""The snapshot can be checked with no network access or credentials."""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from replay import DEFAULT, load, main, replay  # noqa: E402


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.data = load(DEFAULT)

    def test_snapshot(self):
        rows = replay(self.data)
        self.assertEqual([row[3:] for row in rows], [
            ("0.370000", "0.740000"), ("0.540000", "1.080000"),
            ("2.050000", "4.100000"), ("0.000174", "0.000348"),
            ("0.000222", "0.000443"), ("0.000042", "0.000083"),
        ])

    def test_cli_never_fetches_links(self):
        with patch("socket.socket", side_effect=AssertionError("network disabled")):
            for args in ([], [str(DEFAULT)]):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(main(args), 0)
                self.assertIn("Verified 12", out.getvalue())

    def test_bad_file_does_not_echo_the_contents(self):
        with tempfile.TemporaryDirectory() as base:
            path = Path(base) / "bad.json"
            for payload in [b"PRIVATE", b"{}",
                            b'{"schema_version":1,"source":"PRIVATE"}',
                            b"x" * 1_048_577]:
                path.write_bytes(payload)
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    self.assertEqual(main([str(path)]), 1)
                self.assertFalse(out.getvalue())
                self.assertNotIn("PRIVATE", err.getvalue())

    def test_disagrees_by_one_microdollar(self):
        self.data["cache"]["totals_usd"]["all_peak"] += Decimal("0.000001")
        with self.assertRaisesRegex(ValueError, "total differs"):
            replay(self.data)

    def test_incorrect_cache_split(self):
        self.data["cache"]["tokens_per_request"]["uncached_tokens"] += 1
        with self.assertRaisesRegex(ValueError, "cache split"):
            replay(self.data)

    def test_different_call_counts(self):
        self.data["same_workload"]["rows"][0]["calls"] = 50
        with self.assertRaisesRegex(ValueError, "workloads differ"):
            replay(self.data)

    def test_billed_tokens_must_match_the_observation(self):
        self.data["completed_or_truncated"]["observations"][2]["completion_tokens"] = 25
        with self.assertRaisesRegex(ValueError, "observation"):
            replay(self.data)

    def test_duplicate_tariff(self):
        rates = self.data["micro_usd_per_million_tokens"]
        rates[-1] = rates[0]
        with self.assertRaisesRegex(ValueError, "three tariffs"):
            replay(self.data)

    def test_boolean_is_not_a_count(self):
        self.data["cache"]["calls"] = True
        with self.assertRaisesRegex(ValueError, "integer"):
            replay(self.data)

    def test_wrong_rate_unit(self):
        self.data["micro_usd_per_million_tokens"][0]["peak"]["in"] = Decimal("0.4")
        with self.assertRaisesRegex(ValueError, "integer"):
            replay(self.data)

    def test_extra_observation_is_not_silently_ignored(self):
        observations = self.data["completed_or_truncated"]["observations"]
        observations.append(observations[0])
        with self.assertRaisesRegex(ValueError, "observations"):
            replay(self.data)


if __name__ == "__main__":
    unittest.main()
