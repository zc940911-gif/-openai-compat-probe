#!/usr/bin/env python3
"""openai-compat-probe — measure what an OpenAI-compatible endpoint actually does.

Standard library only. No SDK, no pip install, Python 3.9+.

Four questions, in the order they are usually guessed wrong:

  1. stream   Does this endpoint really stream, or does it deliver one lump at the end?
  2. usage    What is actually in the usage block, and do the cache counters add up?
  3. cache    Does the same prefix produce a hit on the second and third call?
  4. errors   What does a failure look like - a JSON envelope, an HTML page, or nothing?

Everything printed is measured in this run. Nothing is inferred from documentation,
and no vendor is assumed: point it at any base URL that speaks /chat/completions.

Configuration is read from the environment so a key never lands in shell history
that gets committed:

    PROBE_BASE_URL   default https://api.openai.com/v1
    PROBE_API_KEY    bearer token (may be empty for a local mock server)
    PROBE_MODEL      required for stream/usage/cache - there is no sensible default,
                     because the model id is exactly the thing that differs per vendor

Examples:

    PROBE_MODEL=deepseek-chat PROBE_API_KEY=sk-... ./probe.py all
    PROBE_MODEL=deepseek-chat PROBE_API_KEY=sk-... ./probe.py cache --doc contract.txt
    PROBE_MODEL=deepseek-chat PROBE_API_KEY=sk-... ./probe.py stream --json

Exit codes: 0 all requested checks completed, 1 a check failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Iterable

UA = "openai-compat-probe/0.1 (+https://github.com/)"
DEFAULT_BASE = os.environ.get("PROBE_BASE_URL", "https://api.openai.com/v1")


# --------------------------------------------------------------------------- http


def _request(url: str, api_key: str, payload: dict[str, Any], timeout: float,
             stream: bool) -> urllib.request.Request:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "text/event-stream" if stream else "application/json")
    req.add_header("User-Agent", UA)
    if api_key:
        req.add_header("Authorization", "Bearer " + api_key)
    return req


def _headers_of(resp_or_err: Any) -> dict[str, str]:
    try:
        return {k.lower(): v for k, v in resp_or_err.headers.items()}
    except Exception:
        return {}


def _error_envelope(exc: urllib.error.HTTPError) -> dict[str, Any]:
    """Capture the failure shape. A gateway and a CDN fail in visibly different ways."""
    # Read the headers before closing: after close() the response object is unusable
    # on some urllib builds, and a ResourceWarning here would surface in a caller's CI.
    headers = _headers_of(exc)
    try:
        raw = exc.read(6000)
    except Exception:
        raw = b""
    finally:
        try:
            exc.close()
        except Exception:
            pass
    text = raw.decode("utf-8", errors="replace")
    kind = "json" if text.lstrip()[:1] in "{[@" else ("html" if text.lstrip()[:1] == "<" else "text")
    try:
        body: Any = json.loads(text)
    except json.JSONDecodeError:
        body = text[:600]
    return {
        "status": exc.code,
        "shape": kind,
        "x_request_id": headers.get("x-request-id"),
        "retry_after": headers.get("retry-after"),
        "body": body,
    }


# ---------------------------------------------------------------------- sse stream


def stream_once(base: str, api_key: str, model: str, messages: list[dict[str, str]],
                max_tokens: int, timeout: float) -> dict[str, Any]:
    """One streaming call, timed per line as it arrives off the socket.

    urllib's response object is line-buffered off the socket, so `for raw in resp`
    yields as bytes actually arrive. That is what makes ttft meaningful: measuring
    after the body is collected would report "not streaming" for every endpoint.
    """
    url = base.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
    }
    t0 = time.monotonic()
    try:
        resp = urllib.request.urlopen(_request(url, api_key, payload, timeout, True),
                                      timeout=timeout)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": _error_envelope(exc)}
    except Exception as exc:  # socket timeout, DNS, TLS - all interesting
        return {"ok": False, "error": {"status": None, "shape": "transport",
                                       "body": f"{type(exc).__name__}: {exc}"}}

    headers = _headers_of(resp)
    ttft: float | None = None
    chunks = 0
    chars = 0
    gaps: list[float] = []
    last_t = t0
    usage: dict[str, Any] | None = None
    finish_reason: str | None = None
    saw_done = False
    first_byte: float | None = None

    try:
        for raw in resp:
            now = time.monotonic()
            if first_byte is None:
                first_byte = now - t0
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            if not line.startswith("data:"):
                # Blank keep-alive lines and ":comment" frames are not data.
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                saw_done = True
                break
            try:
                ev = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(ev.get("usage"), dict):
                usage = ev["usage"]
            choices = ev.get("choices") or []
            if not choices:
                # usage-only event: a real shape on some gateways, and the reason
                # choices[0] indexing dies on the last event instead of the first.
                continue
            if choices[0].get("finish_reason"):
                finish_reason = choices[0]["finish_reason"]
            delta = choices[0].get("delta") or {}
            piece = delta.get("content") or delta.get("reasoning_content")
            if not piece:
                continue
            if ttft is None:
                ttft = now - t0
            else:
                gaps.append(now - last_t)
            last_t = now
            chunks += 1
            chars += len(piece)
    except Exception as exc:
        return {"ok": False, "error": {"status": None, "shape": "midstream",
                                       "body": f"{type(exc).__name__}: {exc}",
                                       "ttft": ttft, "chunks": chunks}}
    finally:
        try:
            resp.close()
        except Exception:
            pass

    total = time.monotonic() - t0
    return {
        "ok": True,
        "ttfb": round(first_byte, 3) if first_byte is not None else None,
        "ttft": round(ttft, 3) if ttft is not None else None,
        "total": round(total, 3),
        "chunks": chunks,
        "chars": chars,
        "max_gap": round(max(gaps), 3) if gaps else None,
        "finish_reason": finish_reason,
        "saw_done": saw_done,
        "usage": usage,
        "x_request_id": headers.get("x-request-id"),
        "transfer_encoding": headers.get("transfer-encoding"),
        "content_encoding": headers.get("content-encoding"),
        "verdict": classify(ttft, total, chunks),
    }


def classify(ttft: float | None, total: float, chunks: int) -> str:
    """Deliberately conservative. Short calls cannot distinguish buffering from speed."""
    if chunks == 0:
        return "no-content-delta"
    if chunks == 1:
        return "one-lump"          # the whole answer in a single event
    if total < 1.0:
        return "streaming-fast"    # too quick to judge buffering
    if ttft is None:
        return "no-content-delta"
    if ttft / total > 0.5:
        return "buffered-suspect"  # first delta landed near the end
    return "streaming"


# ---------------------------------------------------------------------------- usage


def normalize_usage(u: dict[str, Any] | None) -> dict[str, Any] | None:
    """Read both counter spellings and check the arithmetic.

    prompt_cache_hit_tokens is DeepSeek's spelling; prompt_tokens_details.cached_tokens
    is OpenAI's. A client reading only one reports zero against a provider that uses
    the other, which says nothing about whether the cache worked.

    Cached tokens are a SUBSET of prompt_tokens. The identity is
    prompt_tokens = uncached + cached, so adding cached on top of prompt
    over-reports cost by exactly the hit ratio.
    """
    if not u:
        return None
    details = u.get("prompt_tokens_details") or {}
    cached_openai = details.get("cached_tokens")
    cached_deepseek = u.get("prompt_cache_hit_tokens")
    miss = u.get("prompt_cache_miss_tokens")
    prompt = u.get("prompt_tokens")
    resolved = cached_openai if cached_openai is not None else cached_deepseek

    present = {
        "prompt_tokens": prompt,
        "completion_tokens": u.get("completion_tokens"),
        "total_tokens": u.get("total_tokens"),
        "prompt_tokens_details.cached_tokens": cached_openai,
        "prompt_cache_hit_tokens": cached_deepseek,
        "prompt_cache_miss_tokens": miss,
    }
    arithmetic = "uncheckable"
    if prompt is not None and resolved is not None and miss is not None:
        arithmetic = "ok" if resolved + miss == prompt else "mismatch"
    elif prompt is not None and resolved is not None:
        arithmetic = "no-miss-counter"   # hit + miss cannot be verified
    hit_ratio = None
    if prompt and resolved is not None:
        hit_ratio = round(resolved / prompt, 4)
    return {
        "fields_present": {k: v for k, v in present.items() if v is not None},
        "resolved_cached": resolved,
        "hit_ratio": hit_ratio,
        "arithmetic": arithmetic,
        "raw": u,
    }


# ---------------------------------------------------------------------------- cache


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def cache_run(base: str, api_key: str, model: str, doc: str, system: str,
              questions: list[str], timeout: float) -> list[dict[str, Any]]:
    """Same prefix three times, volatile content last.

    The fingerprint is the payload of this check. Without it, "the cache is broken"
    and "the cache works but my prefix moved" look identical from the outside.
    """
    prefix = system + "\n<document>\n" + doc + "\n</document>"
    fp = fingerprint(prefix)
    rows = []
    for q in questions:
        messages = [
            {"role": "system", "content": prefix},
            {"role": "user", "content": q},
        ]
        r = stream_once(base, api_key, model, messages, 200, timeout)
        nu = normalize_usage(r.get("usage")) if r.get("ok") else None
        rows.append({
            "prefix": fp,
            "question": q[:60],
            "ok": r.get("ok"),
            "prompt_tokens": (nu or {}).get("fields_present", {}).get("prompt_tokens"),
            "cached": (nu or {}).get("resolved_cached"),
            "hit_ratio": (nu or {}).get("hit_ratio"),
            "arithmetic": (nu or {}).get("arithmetic"),
            "error": r.get("error"),
        })
        time.sleep(0.5)
    return rows


# --------------------------------------------------------------------------- report


def line(k: str, v: Any) -> str:
    return f"  {k:<34} {v}"


def report_stream(r: dict[str, Any]) -> None:
    if not r.get("ok"):
        print(line("ERROR", json.dumps(r["error"], ensure_ascii=False)))
        return
    print(line("verdict", r["verdict"]))
    print(line("ttfb / ttft / total (s)", f'{r["ttfb"]} / {r["ttft"]} / {r["total"]}'))
    print(line("chunks / chars", f'{r["chunks"]} / {r["chars"]}'))
    print(line("max gap between deltas", r["max_gap"]))
    print(line("finish_reason", r["finish_reason"]))
    print(line("saw [DONE]", r["saw_done"]))
    print(line("transfer-encoding", r["transfer_encoding"]))
    print(line("content-encoding", r["content_encoding"]))
    print(line("x-request-id", r["x_request_id"]))
    nu = normalize_usage(r.get("usage"))
    if nu:
        print(line("usage fields present", json.dumps(nu["fields_present"], ensure_ascii=False)))
        print(line("resolved cached", nu["resolved_cached"]))
        print(line("hit ratio", nu["hit_ratio"]))
        print(line("hit+miss==prompt", nu["arithmetic"]))


def main(argv: Iterable[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="probe.py",
        description="Measure what an OpenAI-compatible endpoint actually does.",
    )
    p.add_argument("command", choices=["stream", "usage", "cache", "errors", "all"])
    p.add_argument("--base-url", default=DEFAULT_BASE)
    p.add_argument("--model", default=os.environ.get("PROBE_MODEL"))
    p.add_argument("--api-key", default=os.environ.get("PROBE_API_KEY", ""))
    p.add_argument("--prompt", default="List five causes of TCP retransmission, one line each.")
    p.add_argument("--max-tokens", type=int, default=300)
    p.add_argument("--timeout", type=float, default=180.0)
    p.add_argument("--doc", help="file whose contents become the stable cache prefix")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    args = p.parse_args(list(argv) if argv is not None else None)

    needs_model = args.command in ("stream", "usage", "cache", "all")
    if needs_model and not args.model:
        print("error: --model (or $PROBE_MODEL) is required; the model id is the "
              "thing that differs per vendor, so there is no default.", file=sys.stderr)
        return 2

    out: dict[str, Any] = {"base_url": args.base_url, "model": args.model}

    if args.command in ("stream", "usage", "all"):
        msgs = [{"role": "user", "content": args.prompt}]
        r = stream_once(args.base_url, args.api_key, args.model, msgs,
                        args.max_tokens, args.timeout)  # type: ignore[arg-type]
        out["stream"] = r
        if not args.json:
            print("stream")
            report_stream(r)

    if args.command == "cache" or (args.command == "all" and args.doc):
        doc = ""
        if args.doc:
            with open(args.doc, encoding="utf-8") as fh:
                doc = fh.read()
        else:
            out.setdefault("notes", []).append("cache skipped: pass --doc FILE to run it")
        if doc:
            rows = cache_run(
                args.base_url, args.api_key, args.model or "", doc,
                "You are a contract analyst. Answer only from the document below.",
                ["Which clauses mention liability caps?",
                 "Which clauses mention termination for convenience?",
                 "List every clause that references a governing law."],
                args.timeout,
            )
            out["cache"] = rows
            if not args.json:
                print("\ncache   (same prefix three times; fingerprint identifies the bytes)")
                for row in rows:
                    print(line("prefix", row["prefix"]))
                    print(line("  prompt / cached / hit", f'{row["prompt_tokens"]} / '
                                                         f'{row["cached"]} / {row["hit_ratio"]}'))
                    print(line("  arithmetic", row["arithmetic"]))

    if args.command == "errors":
        # One deliberately invalid model id: harmless, and it exposes the envelope.
        r = stream_once(args.base_url, args.api_key, "__probe_no_such_model__",
                        [{"role": "user", "content": "hi"}], 8, args.timeout)
        out["errors"] = r.get("error")
        if not args.json:
            print("errors  (invalid model id on purpose, to capture the failure shape)")
            print(line("result", json.dumps(r.get("error"), ensure_ascii=False, indent=2)[:1200]))

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))

    failed = False
    if isinstance(out.get("stream"), dict) and not out["stream"].get("ok"):
        failed = True
    if out.get("errors") and not out["errors"].get("status"):
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
