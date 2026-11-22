#!/usr/bin/env python3
"""Tests for probe.py, run against a local mock endpoint. No network, no API key.

    python tests/test_probe.py            # verbose
    python -m unittest discover -s tests  # same thing

These exist because the README makes specific claims about verdicts and field
resolution. A README that prints output the code cannot produce is worse than no
README, so every claim in it is asserted here.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import mock_server  # noqa: E402

_spec = importlib.util.spec_from_file_location("probe", os.path.join(ROOT, "probe.py"))
assert _spec and _spec.loader
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)


class ProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd, cls.port, cls.thread = mock_server.serve(0)
        cls.base = f"http://127.0.0.1:{cls.port}/v1"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()

    def run_probe(self, *argv: str) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = probe.main([*argv, "--base-url", self.base, "--json"])
        return code, buf.getvalue()

    # ---------------------------------------------------------------- streaming

    def test_real_stream_is_many_chunks(self) -> None:
        code, out = self.run_probe("stream", "--model", "mock-stream")
        self.assertEqual(code, 0)
        doc = json.loads(out)
        s = doc["stream"]
        self.assertTrue(s["ok"])
        self.assertEqual(s["chunks"], 4, "four content deltas expected")
        # a local mock finishes in milliseconds, so "streaming-fast" is the honest
        # verdict there; what matters is that it is not "one-lump" or "buffered"
        self.assertIn(s["verdict"], ("streaming", "streaming-fast"))
        self.assertEqual(s["finish_reason"], "stop")
        self.assertTrue(s["saw_done"])
        self.assertEqual(s["x_request_id"], "mock-request-id-0001")

    def test_one_lump_is_detected(self) -> None:
        code, out = self.run_probe("stream", "--model", "mock-lump")
        self.assertEqual(code, 0)
        s = json.loads(out)["stream"]
        self.assertEqual(s["chunks"], 1)
        self.assertEqual(s["verdict"], "one-lump",
                         "a single-data-event response must not be called streaming")

    # -------------------------------------------------------------------- usage

    def test_usage_only_event_with_empty_choices_is_parsed(self) -> None:
        """The shape that makes unconditional choices[0] indexing die."""
        code, out = self.run_probe("usage", "--model", "mock-usage-only")
        self.assertEqual(code, 0)
        s = json.loads(out)["stream"]
        self.assertIsNotNone(s["usage"], "usage in an empty-choices event must be captured")
        nu = probe.normalize_usage(s["usage"])
        self.assertEqual(nu["resolved_cached"], 900)
        self.assertEqual(nu["hit_ratio"], 0.9)
        self.assertEqual(nu["arithmetic"], "ok", "900 + 100 == 1000")

    def test_inconsistent_counters_are_reported_not_hidden(self) -> None:
        code, out = self.run_probe("usage", "--model", "mock-mismatch")
        self.assertEqual(code, 0)
        nu = probe.normalize_usage(json.loads(out)["stream"]["usage"])
        self.assertEqual(nu["arithmetic"], "mismatch", "900 + 200 != 1000 must be surfaced")

    def test_no_miss_counter_is_uncheckable(self) -> None:
        nu = probe.normalize_usage({"prompt_tokens": 100,
                                    "prompt_cache_hit_tokens": 60})
        self.assertEqual(nu["arithmetic"], "no-miss-counter")
        self.assertEqual(nu["resolved_cached"], 60)

    def test_cached_zero_is_zero_not_none(self) -> None:
        """0 is a real measurement; treating it as missing is how hit rates get faked."""
        nu = probe.normalize_usage({"prompt_tokens": 10, "prompt_cache_hit_tokens": 0,
                                    "completion_tokens": 1})
        self.assertEqual(nu["resolved_cached"], 0)
        self.assertEqual(nu["hit_ratio"], 0.0)

    # ------------------------------------------------------------------- errors

    def test_error_envelope_is_captured(self) -> None:
        """`errors` succeeds by obtaining an envelope; that is the whole check."""
        code, out = self.run_probe("errors")
        self.assertEqual(code, 0, "capturing an error envelope completes the check")
        err = json.loads(out)["errors"]
        self.assertEqual(err["status"], 404)
        self.assertEqual(err["shape"], "json")
        self.assertEqual(err["body"]["error"]["code"], "model_not_found")
        self.assertEqual(err["x_request_id"], "mock-request-id-err")

    def test_unreachable_endpoint_is_a_failure(self) -> None:
        """No envelope at all is the case that must exit non-zero."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = probe.main(["errors", "--base-url", "http://127.0.0.1:1/v1", "--json"])
        self.assertEqual(code, 1, "a transport failure is a failed check")

    # -------------------------------------------------------------------- usage

    def test_missing_model_is_a_usage_error(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = probe.main(["stream", "--base-url", self.base])
        self.assertEqual(code, 2, "no model id must be a usage error, not a network call")

    # ----------------------------------------------------------------- classify

    def test_classify_is_conservative_on_fast_responses(self) -> None:
        self.assertEqual(probe.classify(0.01, 0.05, 3), "streaming-fast")
        self.assertEqual(probe.classify(None, 3.0, 0), "no-content-delta")
        self.assertEqual(probe.classify(4.0, 5.0, 200), "buffered-suspect")
        self.assertEqual(probe.classify(0.3, 5.0, 200), "streaming")


if __name__ == "__main__":
    unittest.main(verbosity=2)
