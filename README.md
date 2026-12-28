# openai-compat-probe

Measure streaming, cache usage and error responses from an OpenAI-compatible
chat endpoint using Python 3.9+ and the standard library.

## Try the offline example first

```bash
git clone https://github.com/zc940911-gif/-openai-compat-probe.git openai-compat-probe
cd openai-compat-probe
python -m unittest discover -s tests
python examples/estimate.py examples/usage.json --rates 0.25 0.006 1.45 --requests 1000
```

The tests use a local mock server. The [calculator](examples/estimate.py) reads
a local file or standard input. Neither needs a key or calls a model provider.
Use `python3` or `py -3` if that is how your system runs Python 3.

The [sample usage](examples/usage.json) is synthetic. One response reports
1,000 input tokens, including 800 cached tokens, and 200 output tokens.
Supply the rates as **USD per million** in this order — uncached input,
cached input, output. Use prices for the endpoint and time of the request.

| Component | Tokens per request | Rate | Cost in millionths of a dollar |
| --- | ---: | ---: | ---: |
| Uncached input | 200 | 0.25 | 50 |
| Cached input | 800 | 0.006 | 4.8 |
| Output | 200 | 1.45 | 290 |

The sum is 344.8 microdollars. Rounding up once per request makes **$0.000345**
per request and **$0.345000** for 1,000 identical requests. Rounding the whole
batch instead would give $0.344800. Providers can use different rounding rules.

To check an existing probe report, pass its filename in place of
`examples/usage.json`. The script reads `stream.usage`, `usage` or a usage
object by itself. It treats `prompt_cache_hit_tokens` and
`prompt_tokens_details.cached_tokens` as aliases. If counters conflict, it
stops. With missing cache data, use `--assume-uncached` only to price a
cold-cache scenario. Keep real reports private. They can contain model output.

**Project disclosure.** The maintainer also operates Modelry, an independent
API provider. The example uses a snapshot of Modelry’s off-peak
`deepseek-chat` rates on 2026-12-19. Check the
[interactive cost calculator](https://tokenaimodels.com/deepseek-api-cost-calculator?utm_source=github&utm_medium=referral&utm_campaign=compat_probe#calc-model=deepseek-chat&input=1000&cached=800&output=200&calls=1000&peakCalls=0)
for current rates or the [first request guide](https://tokenaimodels.com/start?utm_source=github&utm_medium=referral&utm_campaign=compat_probe)
for setup. You can run the probe against other compatible services.

## Reproduce the cost examples

Run `python examples/replay.py` from the repository root. The script checks
six cases and prints twelve totals using a [local JSON snapshot](examples/modelry-usage.json)
from Modelry, reviewed on 2026-12-26 UTC. It uses the same estimator as the
example above. No API key, account, HTTP request or installation is needed.

| Example | Calls | All off-peak (USD) | All peak (USD) |
| --- | ---: | ---: | ---: |
| Chat Lite | 1,000 | 0.37 | 0.74 |
| Chat | 1,000 | 0.54 | 1.08 |
| Reasoner | 1,000 | 2.05 | 4.10 |
| Reasoner, length limit | 1 | 0.000174 | 0.000348 |
| Reasoner, normal stop | 1 | 0.000222 | 0.000443 |
| Chat, partial cache hit | 1 | 0.000042 | 0.000083 |

The first three rows hold usage fixed at 1,000 uncached input tokens and 200
output tokens per request. The [comparison](https://tokenaimodels.com/blog/deepseek-chat-vs-deepseek-reasoner?utm_source=github&utm_medium=referral&utm_campaign=compat_probe)
explains how reasoning tokens can change actual costs. The two Reasoner rows
price individual observations with 89 input tokens and 16 or 26 output tokens.
A length limit can leave the visible answer empty. The final row prices 409
input tokens, including 256 cache hits, and one output token.

The estimator adds the three token charges and rounds up once per request
to a whole microdollar. These examples exclude tax, discounts and temporary
credit holds. Results do not measure model quality, latency or reliability.
To check a newer file, save the [published JSON](https://tokenaimodels.com/usage-examples.json)
locally and run `python examples/replay.py path/to/usage-examples.json`.
A mismatch exits with status 1. This checks arithmetic and consistency
within the file. Check the rate date and source separately.

### Optional Postman example

The [Modelry starter](examples/modelry-starter/README.md) includes two catalog
checks, an offline cost planner and a separate chat request. The catalog
checks do not run inference. The optional chat request spends account credit.
Download the HTML file and open it locally to compare your token counts.
The example is provided by the operator of Modelry. It is separate from
`probe.py` and does not change which endpoint the probe uses.

## Running a live check

Live probes make real requests and can consume credit. Set `PROBE_BASE_URL`,
`PROBE_API_KEY` and `PROBE_MODEL` together for the **same service**. Load
the key from a secret manager or a protected environment. Check the destination
before sending any key. For example, in Bash with the key already loaded,

```bash
: "${PROBE_BASE_URL:?Set the endpoint including /v1}"
: "${PROBE_API_KEY:?Load the key for that endpoint}"
: "${PROBE_MODEL:?Set the request model}"
python probe.py stream --max-tokens 20
```

Four questions, in the order they are usually guessed wrong:

| command | question |
|---|---|
| `stream` | Does this endpoint really stream, or deliver one lump at the end? |
| `usage` | What is in the usage block, and do the cache counters add up? |
| `cache` | Does the same prefix hit on the second and third call? |
| `errors` | What does a failure look like — JSON envelope, HTML page, or nothing? |

Every number comes from this run. Nothing is inferred from documentation.

---

## Why this exists

Three failures account for most "the API is broken" reports, and all three are
measurement problems rather than provider problems.

**1. "It doesn't stream."** Measuring after `response.text` or after collecting the
body reports `not streaming` for *every* endpoint, because by then the whole body has
already arrived. Streaming has to be timed per line off the socket.

**2. "Cache doesn't work."** Providers report cache hits under two different field
names — `prompt_cache_hit_tokens` (DeepSeek) and `prompt_tokens_details.cached_tokens`
(OpenAI). A client that reads only one sees `0` against a provider that uses the other,
and that mismatch has nothing to do with whether the cache hit. And cached tokens are a
**subset** of `prompt_tokens`, not an addition: `prompt_tokens = uncached + cached`.
Counting cached tokens on top of the prompt total inflates the input count and can distort a cost estimate.

**3. "The error is unreadable."** A gateway, a reverse proxy, and a CDN fail in visibly
different shapes — a JSON envelope with an `x-request-id`, an nginx HTML page, or an empty
body with a 502. Which one you got determines where you look next.

---

## Install

Nothing to install. One file:

```bash
curl -O https://raw.githubusercontent.com/zc940911-gif/-openai-compat-probe/main/probe.py
chmod +x probe.py
```

Use environment variables for the endpoint, model and credentials.

| variable | meaning |
|---|---|
| `PROBE_BASE_URL` | default `https://api.openai.com/v1` |
| `PROBE_API_KEY` | bearer token; may be empty against a local mock server |
| `PROBE_MODEL` | **required** for `stream` / `usage` / `cache` |

There is deliberately no default model id: the model id is exactly the thing that differs
per vendor, and guessing it silently produces a 404 that looks like an auth problem.

---

## Commands

### `stream` — is it really streaming?

```bash
python probe.py stream
```

```
stream
  verdict                            streaming
  ttfb / ttft / total (s)            0.41 / 0.55 / 4.82
  chunks / chars                     218 / 740
  max gap between deltas             0.63
  finish_reason                      stop
  saw [DONE]                         True
  transfer-encoding                  chunked
  content-encoding                   None
  x-request-id                       8f2c1e...
  usage fields present               {"prompt_tokens": 31, "completion_tokens": 412, ...}
  resolved cached                    0
  hit ratio                          0.0
  hit+miss==prompt                   uncheckable
```

`verdict` is deliberately conservative:

| verdict | meaning |
|---|---|
| `streaming` | first delta arrived well before the last, many chunks |
| `streaming-fast` | total under 1s — too quick to distinguish buffering from speed |
| `buffered-suspect` | first delta landed after more than half the total time |
| `one-lump` | the entire answer in a single event; nothing client-side fixes this |
| `no-content-delta` | events arrived but none carried content — check `reasoning_content` |

A `ttfb` close to `total` is the signature of a buffered response: the first byte arrived
when the last byte did. `content-encoding: gzip` on an SSE response is a common cause and
is invisible in most SDKs.

### `usage` — what is in the usage block

Runs the same call as `stream` and unpacks the counters. Prints which spellings were
present, resolves `cached` across both, and checks the arithmetic:

| `hit+miss==prompt` | meaning |
|---|---|
| `ok` | both counters present and they sum to `prompt_tokens` |
| `mismatch` | they do not sum — the provider's own accounting is inconsistent |
| `no-miss-counter` | only the hit counter was reported, so it cannot be verified |
| `uncheckable` | no cached counter at all |

### `cache` — same prefix, three times

```bash
python probe.py cache --doc contract.txt
```

Builds one stable prefix (`system` + document) and asks three different questions against
it, printing the **SHA-256 fingerprint** of the prefix next to the hit count.

```
cache   (same prefix three times; fingerprint identifies the bytes)
  prefix                             3f9a1c74b2de
    prompt / cached / hit            4128 / 0 / 0.0
  prefix                             3f9a1c74b2de
    prompt / cached / hit            4128 / 4102 / 0.9937
  prefix                             3f9a1c74b2de
    prompt / cached / hit            4128 / 4102 / 0.9937
```

The fingerprint is the point. Without it, **"the cache is broken"** and **"the cache works
but my prefix moved"** look identical from the outside, and you cannot tell which one you
fixed:

- fingerprint identical, `cached` stays 0 → the break is not in your content. Look at
  whether something between you and the model rewrites the request body.
- fingerprint changes between calls → diff the serialised prefixes. It will be a
  timestamp, a dict ordering, or a regenerated schema.
- first call 0, later calls high → normal; the first call is what populates the cache.

Note that an identical prefix is **necessary but not sufficient** on some providers.
DeepSeek's current cache, for instance, requires *fully matching* a persisted cache prefix
unit, and units are created at request boundaries, by common-prefix detection, and at
fixed token intervals inside long inputs — so two requests can share a long identical
prefix and still miss, because neither lands on a unit boundary.

### `errors` — what a failure looks like

Sends one request with a deliberately invalid model id and prints the response shape. On a
JSON envelope it also shows `x-request-id` and `Retry-After` when present. Harmless: an
unknown model id is rejected before generation starts, so it costs nothing.

---

## Options

```
--base-url URL     endpoint root, default $PROBE_BASE_URL or https://api.openai.com/v1
--model ID         required for stream/usage/cache
--api-key KEY      default $PROBE_API_KEY
--prompt TEXT      the question used by stream/usage
--max-tokens N     default 300
--timeout SEC      default 180; set this above your worst-case time-to-first-token
--doc FILE         the stable prefix for `cache`
--json             machine-readable output, for CI
```

Exit codes: `0` all requested checks completed, `1` a check failed, `2` usage error. Suitable
for a pre-deploy smoke test:

```bash
python probe.py stream --json \
  | jq -e '.stream.verdict | startswith("streaming")'
```

---

## Scope of probe.py

- **No performance benchmarking.** It measures shape, not throughput, and one call is not
  a distribution.
- **No price comparison.** It reads whatever `usage` reports; it does not know rates.
- **No concurrency testing.** One request at a time, by design — a load generator that
  also claims to diagnose is trustworthy at neither.
- **No vendor knowledge.** Nothing is hardcoded about any provider. Two field spellings are
  understood because those are the two that exist in the wild; anything else shows up as
  "uncheckable" rather than being guessed at.

## License

MIT. See [LICENSE](LICENSE).
