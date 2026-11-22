# openai-compat-probe

Measure what an OpenAI-compatible endpoint **actually does**, rather than what its
docs say it does.

Standard library only. No SDK, no `pip install`, Python 3.9+. Point it at any base
URL that speaks `/chat/completions`.

```bash
git clone https://github.com/zc940911-gif/-openai-compat-probe
cd openai-compat-probe
PROBE_MODEL=<model-id> PROBE_API_KEY=<key> ./probe.py all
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
Adding them over-reports cost by exactly the hit ratio, so the better the cache performs,
the wronger the number gets.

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

Configuration is read from the environment so a key never lands in a shell history that
gets committed:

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
PROBE_MODEL=deepseek-chat PROBE_API_KEY=sk-... ./probe.py stream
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
PROBE_MODEL=deepseek-chat PROBE_API_KEY=sk-... ./probe.py cache --doc contract.txt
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
PROBE_MODEL=deepseek-chat PROBE_API_KEY=$KEY ./probe.py stream --json \
  | jq -e '.stream.verdict | startswith("streaming")'
```

---

## What this does not do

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
