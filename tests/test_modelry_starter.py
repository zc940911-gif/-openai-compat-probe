"""Offline contract checks. Never contact a provider or load a real key."""
import base64
from decimal import Decimal, ROUND_CEILING
import hashlib
import json
from pathlib import Path
import re
import unittest
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[1] / "examples" / "modelry-starter"


def read(name):
    return (ROOT / name).read_text(encoding="utf8")


def data(name):
    return json.loads(read(name))


class StarterTest(unittest.TestCase):
    def test_catalog_separate_from_paid_sample(self):
        documents = [
            data("01-Catalog.postman_collection.json"),
            data("02-Optional-Uses-Credit.postman_collection.json"),
        ]
        self.assertEqual([len(d["item"]) for d in documents], [2, 1])
        index = 0
        for d in documents:
            self.assertEqual(set(d), {"info", "item", "auth"})
            self.assertEqual(d["auth"], {"type": "noauth"})
            for item in d["item"]:
                self.assertEqual(set(item), {"name", "protocolProfileBehavior", "request", "response"})
                self.assertFalse(item["protocolProfileBehavior"]["followRedirects"])
                self.assertEqual(item["response"], [])
                req = item["request"]
                self.assertEqual(req["auth"], {"type": "noauth"})
                url = req["url"]
                self.assertEqual(url["protocol"], "https")
                self.assertEqual(url["host"], ["api", "tokenaimodels", "com"])
                path = "/".join(url["path"])
                self.assertEqual(path, "v1/models" if index < 2 else "v1/chat/completions")
                self.assertEqual(url["raw"], "https://api.tokenaimodels.com/" + path)
                self.assertEqual(req["method"], "GET" if index < 2 else "POST")
                headers = {h["key"]: h["value"] for h in req["header"]}
                self.assertEqual(len(headers), len(req["header"]))
                self.assertEqual(headers.get("Authorization"),
                                 "Bearer {{vault:modelry-key}}" if index else None)
                if index < 2:
                    self.assertNotIn("body", req)
                else:
                    self.assertEqual(json.loads(req["body"]["raw"]), {
                        "messages": [{"role": "user", "content": "Reply with the word OK."}],
                        "model": "deepseek-chat-lite", "stream": False, "max_tokens": 32,
                    })
                index += 1

    def test_costs_are_rounded_per_request(self):
        x = data("sample-costs.json")
        self.assertEqual(len(x["examples"]), 12)
        for row in x["examples"]:
            inp, cached, out = (row[k] for k in ("input", "cached", "output"))
            model = row["model"]
            self.assertTrue(0 <= cached <= inp)
            self.assertTrue(0 <= row["peakCalls"] <= row["calls"])
            for window, key in [("offpeak", "offMicro"), ("peak", "peakMicro")]:
                r = x["rates"][model][window]
                unit = sum(Decimal(str(r[k])) * count for k, count in
                           [("input", inp - cached), ("cached_input", cached), ("output", out)])
                self.assertEqual(int(unit.to_integral_value(rounding=ROUND_CEILING)), row[key])
            self.assertEqual(row["mixedMicro"], row["offMicro"] * (row["calls"] - row["peakCalls"])
                             + row["peakMicro"] * row["peakCalls"])
            url = urlsplit(row["check"])
            self.assertEqual((url.scheme, url.netloc, url.path),
                             ("https", "tokenaimodels.com", "/deepseek-api-cost-calculator"))
            self.assertTrue(url.fragment.startswith("calc-"))
            self.assertEqual(parse_qs(url.fragment[5:]),
                             {k: [str(row[k])] for k in
                              ("model", "input", "cached", "output", "calls", "peakCalls")})

    def test_offline_calculator(self):
        page = read("Cost-planner.html")
        scripts = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
        self.assertEqual(len(scripts), 1)
        self.assertIn("default-src 'none'", page)
        digest = base64.b64encode(hashlib.sha256(scripts[0].encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + digest + "'", page)
        self.assertNotRegex(scripts[0], r"fetch\(|XMLHttpRequest|sendBeacon|WebSocket|localStorage|eval\(")
        self.assertNotIn("{{vault:", page)


if __name__ == "__main__":
    unittest.main()
