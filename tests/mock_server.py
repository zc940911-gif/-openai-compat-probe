#!/usr/bin/env python3
"""A local OpenAI-compatible mock, so probe.py can be tested without a key.

Each model id triggers one specific behaviour, which is how the four verdicts and
the usage normalisation get exercised deterministically:

    mock-stream      several content deltas, then a usage-only event, then [DONE]
    mock-lump        the whole answer as a single delta (the buffered signature)
    mock-usage-only usage in a separate event with an EMPTY choices array
    mock-mismatch    hit + miss != prompt_tokens (a provider accounting bug)
    mock-error       401 with the standard OpenAI error envelope

Run standalone for manual poking:

    python tests/mock_server.py 8899
    PROBE_BASE_URL=http://127.0.0.1:8899/v1 PROBE_MODEL=mock-stream python probe.py stream
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _chunk(content: str | None = None, finish: str | None = None) -> dict:
    delta = {} if content is None else {"content": content}
    return {
        "id": "chatcmpl-mock",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "mock",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def _usage(prompt: int, cached: int, out: int, miss: int | None = None) -> dict:
    u: dict = {
        "prompt_tokens": prompt,
        "completion_tokens": out,
        "total_tokens": prompt + out,
        "prompt_tokens_details": {"cached_tokens": cached},
        "prompt_cache_hit_tokens": cached,
    }
    if miss is not None:
        u["prompt_cache_miss_tokens"] = miss
    return u


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # silence the default stderr noise
        pass

    def _sse_start(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("x-request-id", "mock-request-id-0001")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

    def _write(self, payload: dict | str) -> None:
        body = payload if isinstance(payload, str) else json.dumps(payload)
        frame = f"data: {body}\n\n".encode("utf-8")
        # http.server does the chunked framing for us via this header path
        self.wfile.write(("%x\r\n" % len(frame)).encode() + frame + b"\r\n")
        self.wfile.flush()

    def _end(self) -> None:
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/").endswith("/models"):
            body = json.dumps({"object": "list", "data": [
                {"id": "mock-stream", "object": "model", "owned_by": "mock"},
            ]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            req = {}
        model = str(req.get("model") or "")

        if model == "mock-error" or not model.startswith("mock-"):
            body = json.dumps({"error": {
                "message": "The model does not exist or you do not have access to it.",
                "type": "invalid_request_error",
                "code": "model_not_found",
            }}).encode()
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("x-request-id", "mock-request-id-err")
            self.end_headers()
            self.wfile.write(body)
            return

        if model == "mock-lump":
            self._sse_start()
            self._write(_chunk("All of the answer, in one event."))
            self._write(_chunk(finish="stop"))
            self._write(json.dumps({"usage": _usage(50, 0, 8, miss=50)}))
            self._write("[DONE]")
            self._end()
            return

        if model == "mock-usage-only":
            self._sse_start()
            self._write(_chunk("part one "))
            self._write(_chunk("part two"))
            self._write(_chunk(finish="stop"))
            # a real shape on several gateways: usage with an EMPTY choices array
            self._write({
                "id": "chatcmpl-mock",
                "object": "chat.completion.chunk",
                "choices": [],
                "usage": _usage(1000, 900, 12, miss=100),
            })
            self._write("[DONE]")
            self._end()
            return

        if model == "mock-mismatch":
            self._sse_start()
            self._write(_chunk("x"))
            self._write(_chunk(finish="stop"))
            # 900 + 200 = 1100 != 1000 : deliberately inconsistent
            self._write({"choices": [], "usage": _usage(1000, 900, 1, miss=200)})
            self._write("[DONE]")
            self._end()
            return

        # default: mock-stream
        self._sse_start()
        for piece in ("Streaming ", "is ", "several ", "deltas."):
            self._write(_chunk(piece))
        self._write(_chunk(finish="stop"))
        self._write({"choices": [], "usage": _usage(1200, 1024, 9, miss=176)})
        self._write("[DONE]")
        self._end()


def serve(port: int = 0) -> tuple[ThreadingHTTPServer, int, threading.Thread]:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, httpd.server_address[1], thread


if __name__ == "__main__":
    wanted = int(sys.argv[1]) if len(sys.argv) > 1 else 8899
    httpd, actual, _ = serve(wanted)
    print(f"mock OpenAI-compatible endpoint on http://127.0.0.1:{actual}/v1")
    print("models: mock-stream | mock-lump | mock-usage-only | mock-mismatch | mock-error")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        httpd.shutdown()
