#!/usr/bin/env python3
"""
Deepgram-protocol STT shim over the local nemotron STT (jalse-prod-stt-nemotron).

Speaks the exact WebSocket protocol the LiveKit deepgram plugin expects:
  client -> server:  binary PCM16 16k mono frames (100ms), {"type":"KeepAlive"|"Finalize"|"CloseStream"}
  server -> client:  {"type":"SpeechStarted"},
                     {"type":"Results","is_final":true,"speech_final":true,
                      "metadata":{"request_id":...},"channel":{"alternatives":[{"transcript":...}]}},
                     {"type":"UtteranceEnd"}

Endpointing: the client's AudioEnergyFilter already drops long silences, so
utterances are separated by gaps in frame arrival. A gap > GAP_S ends an
utterance. A single worker thread serializes transcription (nemotron is a
single-lock CPU service).

Stdlib only. Run: python3 stt-shim.py   (env: STT_SHIM_PORT, STT_UPSTREAM_URL)
"""
import base64
import json
import os
import queue
import socket
import struct
import threading
import time
import urllib.request

HOST = os.environ.get("STT_SHIM_HOST", "0.0.0.0")
PORT = int(os.environ.get("STT_SHIM_PORT", "8103"))
STT_URL = os.environ.get("STT_UPSTREAM_URL", "http://127.0.0.1:8102").rstrip("/")
SR = 16000
GAP_S = float(os.environ.get("STT_SHIM_GAP", "0.6"))
MIN_S = float(os.environ.get("STT_SHIM_MIN", "0.25"))
MAX_S = float(os.environ.get("STT_SHIM_MAX", "95.0"))  # stay under nemotron's 120s offline cap

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_worker_q = queue.Queue()
_worker_lock = threading.Lock()


def log(msg):
    print(f"[stt-shim {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return buf


def frame_header(payload_len):
    if payload_len < 126:
        return bytes([0x81, payload_len])
    if payload_len < 65536:
        return b"\x81\x7e" + struct.pack(">H", payload_len)
    return b"\x81\x7f" + struct.pack(">Q", payload_len)


def make_wav(pcm):
    out = io_header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
    out += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, SR, SR * 2, 2, 16)
    out += b"data" + struct.pack("<I", len(pcm)) + pcm
    return out


def transcribe_worker():
    while True:
        conn, pcm, req = _worker_q.get()
        t0 = time.time()
        text = ""
        try:
            req2 = urllib.request.Request(
                STT_URL + "/transcribe",
                data=make_wav(pcm),
                headers={"Content-Type": "application/wav"},
            )
            with urllib.request.urlopen(req2, timeout=300) as r:
                j = json.loads(r.read().decode())
            text = (j.get("text") or "").strip()
            log(f"transcribed {len(pcm) / 2 / SR:.1f}s audio in {time.time() - t0:.1f}s -> {len(text)} chars")
        except Exception as e:
            log(f"transcribe failed: {e!r}")
        if text and not conn.closed:
            try:
                conn.send_json({
                    "type": "Results",
                    "is_final": True,
                    "speech_final": True,
                    "metadata": {"request_id": f"local-{req}"},
                    "channel": {"alternatives": [{"transcript": text, "confidence": 0.9}]},
                })
                conn.send_json({"type": "UtteranceEnd"})
            except Exception as e:
                log(f"send failed: {e!r}")
        conn.pending -= 1


class Conn:
    def __init__(self, sock, addr):
        self.sock = sock
        self.addr = addr
        self.buffer = bytearray()
        self.last = None
        self.closed = False
        self.final = False
        self.pending = 0
        self._tx = threading.Lock()
        self._req = 0

    def send_json(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        with self._tx:
            self.sock.sendall(frame_header(len(data)) + data)

    def utterance_started(self):
        self._req += 1
        self.send_json({"type": "SpeechStarted"})

    def flush(self, start_next=True, next_pcm=None):
        """End the buffered utterance. If next_pcm given, begin the next one."""
        if len(self.buffer) >= MIN_S * SR * 2:
            pcm = bytes(self.buffer)
            self.pending += 1
            _worker_q.put((self, pcm, self._req))
            self._req += 1
            log(f"utterance queued: {len(pcm) / 2 / SR:.1f}s (pending={self.pending})")
        self.buffer = bytearray()
        if next_pcm:
            self.buffer.extend(next_pcm)
            self.last = time.monotonic()
            self.utterance_started()

    def _recv_retry(self, n):
        """Read exactly n bytes, retrying across socket timeouts (mid-frame stalls)."""
        buf = b""
        while len(buf) < n:
            try:
                chunk = self.sock.recv(n - len(buf))
            except socket.timeout:
                continue
            if not chunk:
                raise ConnectionError("closed")
            buf += chunk
        return buf

    def _read_frame(self):
        """Read one WS frame. b0 uses a plain recv so socket.timeout propagates (gap check)."""
        b0 = self.sock.recv(1)
        if not b0:
            raise ConnectionError("closed")
        b0 = b0[0]
        b1 = self._recv_retry(1)
        b1 = b1[0]
        if not (b0 & 0x80):
            raise ConnectionError("non-final frame")
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        ln = b1 & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", self._recv_retry(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", self._recv_retry(8))[0]
        mask = self._recv_retry(4) if masked else b""
        payload = self._recv_retry(ln) if ln else b""
        if masked:
            payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
        return opcode, payload

    def serve(self):
        self.sock.settimeout(0.3)
        try:
            while True:
                try:
                    opcode, payload = self._read_frame()
                except socket.timeout:
                    # no frame for a while: endpoint on silence (gap) even without new audio
                    now = time.monotonic()
                    if self.buffer and self.last is not None and (now - self.last) > GAP_S:
                        self.flush(start_next=True, next_pcm=b"")
                    continue
                if opcode == 0x8:  # close
                    break
                if opcode == 0x1:  # text control
                    try:
                        msg = json.loads(payload.decode())
                    except Exception:
                        continue
                    t = msg.get("type")
                    if t == "Finalize" or t == "CloseStream":
                        self.final = True
                        self.flush(start_next=False)
                        if t == "CloseStream":
                            break
                elif opcode == 0x2:  # binary audio
                    now = time.monotonic()
                    if self.last is not None and (now - self.last) > GAP_S and self.buffer:
                        self.flush(start_next=True, next_pcm=payload)
                    else:
                        if not self.buffer:
                            self.utterance_started()
                        self.buffer.extend(payload)
                        self.last = now
                        if len(self.buffer) / 2 / SR > MAX_S:
                            self.flush(start_next=True, next_pcm=b"")
                            if payload:
                                self.buffer.extend(payload)
                                self.utterance_started()
        except (ConnectionError, OSError):
            pass
        finally:
            if not self.closed:
                if self.buffer:
                    self.flush(start_next=False)
                deadline = time.time() + 90
                while self.pending and time.time() < deadline:
                    time.sleep(0.05)
                if self.pending:
                    log(f"dropping {self.pending} pending utterances (timeout)")
            self.closed = True
            try:
                self.sock.close()
            except Exception:
                pass
            log(f"connection closed: {self.addr}")


def http_handshake(sock):
    """Read one HTTP request; returns (path, headers-dict) or None on close."""
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            return None
        data += chunk
        if len(data) > 65536:
            return None
    head = data.split(b"\r\n\r\n", 1)[0].decode(errors="replace")
    lines = head.split("\r\n")
    path = lines[0].split(" ")[1] if len(lines[0].split(" ")) > 1 else ""
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return path, headers


def handle_client(sock, addr):
    hs = http_handshake(sock)
    if hs is None:
        sock.close()
        return
    path, headers = hs
    if "upgrade" not in headers.get("connection", "").lower():
        # plain HTTP: health check etc.
        if path.startswith("/health"):
            body = b'{"status":"ok","engine":"shim-nemotron"}'
            resp = (f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body
        else:
            body = b'{"error":"not found"}'
            resp = (f"HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body
        sock.sendall(resp)
        sock.close()
        return
    key = headers.get("sec-websocket-key", "")
    accept = base64.b64encode(hashlib_sha1(key + GUID)).decode()
    resp = ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode()
    sock.sendall(resp)
    log(f"ws connected: {addr} {path}")
    Conn(sock, addr).serve()


def hashlib_sha1(s):
    import hashlib
    return hashlib.sha1(s.encode()).digest()


def main():
    threading.Thread(target=transcribe_worker, daemon=True).start()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT))
    srv.listen(8)
    log(f"listening on {HOST}:{PORT}, upstream {STT_URL}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    main()
