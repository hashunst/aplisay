#!/usr/bin/env python3
"""Thinking-off proxy for the Aplisay voice pipeline LLM.

Forwards /v1/chat/completions to the local ninfer-serve (default 127.0.0.1:8901)
and injects "enable_thinking": false into the request body unless the caller
already set it. Requests whose model id starts with "deepseek" are routed to
the real DeepSeek API instead (OpenAI-compatible), streamed back chunk-by-chunk.
Every other path (health, models, ...) is passed through untouched, so other
consumers of ninfer-serve are unaffected.

Run: python thinking-proxy.py  (env: PROXY_PORT, PROXY_UPSTREAM, DEEPSEEK_KEY,
DEEPSEEK_UPSTREAM)
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PORT = int(os.environ.get("PROXY_PORT", "8902"))
UPSTREAM = os.environ.get("PROXY_UPSTREAM", "http://127.0.0.1:8901").rstrip("/")
DEEPSEEK_UPSTREAM = os.environ.get("DEEPSEEK_UPSTREAM", "https://api.deepseek.com/v1").rstrip("/")
DEEPSEEK_KEY = os.environ.get("DEEPSEEK_KEY", "")
_lock = threading.Lock()


def log(msg):
    now = datetime.now(timezone.utc)
    print(f"[thinking-proxy {now.strftime('%H:%M:%S.%f')[:-3]}Z] {msg}", flush=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet default access log
        pass

    def _passthrough(self, body: bytes | None, content_type: str | None = None):
        url = UPSTREAM + self.path
        req = urllib.request.Request(url, data=body, method=self.command)
        for k, v in self.headers.items():
            if k.lower() in ("host", "connection", "accept-encoding", "content-length", "content-type"):
                continue
            req.add_header(k, v)
        if body is not None:
            req.add_header("Content-Length", str(len(body)))
            req.add_header("Content-Type", content_type or self.headers.get("Content-Type", "application/json"))
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                ctype = (r.headers.get("Content-Type") or "").lower()
                self.send_response(r.status)
                if ctype.startswith("text/event-stream"):
                    # SSE: relay line-by-line with chunked encoding instead of
                    # buffering the whole completion, so the first token reaches
                    # the caller immediately.
                    self.send_header("Content-Type", r.headers.get("Content-Type") or "text/event-stream")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    ttft = None
                    for line in r:
                        if not line:
                            break
                        if ttft is None:
                            ttft = (time.monotonic() - t0) * 1000
                        self.wfile.write(b"%x\r\n" % len(line) + line + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    log(f"{self.command} {self.path} -> {r.status} stream ttft={(ttft if ttft is not None else -1):.0f}ms total={(time.monotonic() - t0) * 1000:.0f}ms")
                    return
                data = r.read()
                for k, v in r.headers.items():
                    if k.lower() in ("transfer-encoding", "connection", "content-encoding"):
                        continue
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if body is not None or self.command != "GET":
                    self.wfile.write(data)
                log(f"{self.command} {self.path} -> {r.status} in {(time.monotonic() - t0) * 1000:.0f}ms")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            log(f"upstream {e.code} for {self.path}: {detail}")
            self.send_response(e.code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(e.read() if False else detail.encode())
        except Exception as e:
            log(f"upstream error for {self.path}: {e!r}")
            self.send_error(502, str(e))

    def do_GET(self):
        self._passthrough(None)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        if self.path.rstrip("/").endswith("/chat/completions"):
            try:
                obj = json.loads(raw or b"{}")
                ntools = len(obj.get("tools") or [])
                # The LiveKit SDK sends tool_choice: null; ninfer treats that as
                # "no tools" — normalize to "auto" when tools are present.
                if ntools and obj.get("tool_choice") is None:
                    obj["tool_choice"] = "auto"
                model = str(obj.get("model") or "")
                if model.startswith("deepseek") and DEEPSEEK_KEY:
                    # Route deepseek* models to the real DeepSeek API. No
                    # enable_thinking injection (DeepSeek doesn't know that
                    # field); max_completion_tokens becomes max_tokens.
                    if "max_completion_tokens" in obj and "max_tokens" not in obj:
                        obj["max_tokens"] = obj.pop("max_completion_tokens")
                    log(f"chat/completions -> DEEPSEEK: model={model} tools={ntools} tool_choice={obj.get('tool_choice')} stream={obj.get('stream')} max_tokens={obj.get('max_tokens')}")
                    if os.environ.get("PROXY_DUMP_BODY"):
                        log("BODY " + json.dumps(obj, ensure_ascii=False)[:4000])
                    self._deepseek(obj)
                    return
                log(f"chat/completions: model={model} tools={ntools} tool_choice={obj.get('tool_choice')} stream={obj.get('stream')} max_tokens={obj.get('max_tokens') or obj.get('max_completion_tokens')}")
                if os.environ.get("PROXY_DUMP_BODY"):
                    log("BODY " + json.dumps(obj, ensure_ascii=False)[:4000])
                if not obj.get("enable_thinking"):
                    obj["enable_thinking"] = False
                    raw = json.dumps(obj).encode()
            except Exception as e:
                log(f"body inject failed: {e!r}")
        self._passthrough(raw)

    def _deepseek(self, obj):
        """Forward one chat/completions request to DeepSeek and relay the reply.

        Streaming replies are copied chunk-by-chunk with chunked transfer
        encoding so TTS can start on the first token instead of waiting for
        the whole completion.
        """
        body = json.dumps(obj).encode()
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {DEEPSEEK_KEY}",
        }
        if obj.get("stream"):
            headers["Accept"] = "text/event-stream"
        # The worker base URL already carries /v1; DEEPSEEK_UPSTREAM ends in /v1 too.
        path = self.path[3:] if self.path.startswith("/v1/") else self.path
        url = DEEPSEEK_UPSTREAM + path
        req = urllib.request.Request(url, data=body, method="POST", headers=headers)
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                self.send_response(r.status)
                self.send_header("Content-Type", r.headers.get("Content-Type", "application/json"))
                if obj.get("stream"):
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    ttft = None
                    for line in r:
                        if not line:
                            break
                        if ttft is None:
                            ttft = (time.monotonic() - t0) * 1000
                        self.wfile.write(b"%x\r\n" % len(line) + line + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    log(f"deepseek stream done: status={r.status} ttft={(ttft if ttft is not None else -1):.0f}ms total={(time.monotonic() - t0) * 1000:.0f}ms")
                    return
                data = r.read()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                log(f"deepseek done: status={r.status} total={(time.monotonic() - t0) * 1000:.0f}ms")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            log(f"deepseek {e.code} for {self.path}: {detail}")
            payload = detail.encode()
            self.send_response(e.code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception as e:
            log(f"deepseek error for {self.path}: {e!r}")
            self.send_error(502, str(e))

    def replace_header(self, name, value):
        pass

    def do_PUT(self):
        self._passthrough(self._read_body(), self.headers.get("Content-Type"))

    def do_PATCH(self):
        self._passthrough(self._read_body(), self.headers.get("Content-Type"))

    def do_DELETE(self):
        self._passthrough(None)

    def _read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""


def main():
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    log(f"listening on :{PORT} -> {UPSTREAM} (injecting enable_thinking=false)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
