#!/usr/bin/env python3
"""
ElevenLabs-protocol TTS shim over the local Pocket-TTS (cilla-lite) server.

Handles BOTH paths the LiveKit elevenlabs TTS plugin uses:
  1. HTTP one-shot (synthesize()):
       POST /v1/text-to-speech/{voiceId}/stream?output_format=pcm_22050
       body {"text": "..."} -> raw PCM
  2. WebSocket streaming (session streaming TTS):
       GET /v1/text-to-speech/{voiceId}/multi-stream-input?output_format=pcm_22050
       (Upgrade: websocket)
       client -> server text JSON: {text, context_id, [voice_settings], [flush]}
                                  {context_id, close_context:true}
       server -> client text JSON: {context_id, audio:<base64 pcm>, isFinal:bool}
                                   {context_id, type:"flush_done"}
                                   {context_id, error:"..."}

Pocket-TTS outputs 24 kHz WAV; we strip the header and (if the requested rate
differs) resample with numpy. Stdlib + numpy only.

Run: python tts-shim.py   (env: TTS_SHIM_PORT, TTS_UPSTREAM_URL)
"""
import base64
import hashlib
import io
import json
import os
import re
import struct
import sys
import threading
import time
import urllib.request
import wave
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Windows console stdout defaults to cp1252, which cannot encode the Persian text
# we log. Force utf-8 (replacing any truly unencodable char) so a log line can
# never crash the handler and skip the audio send that follows it.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PORT = int(os.environ.get("TTS_SHIM_PORT", "8105"))
TTS_URL = os.environ.get("TTS_UPSTREAM_URL", "http://127.0.0.1:8101").rstrip("/")
LOCAL_VOICES = {"voice1", "voice2"}
DEFAULT_VOICE = os.environ.get("TTS_SHIM_DEFAULT_VOICE", "voice1")
# Synthesise complete sentences as soon as they arrive, instead of waiting for
# the client's flush — the first audio then starts while the rest of the reply
# is still being synthesised. Set TTS_SHIM_INCREMENTAL=0 to go back to
# flush-only batching.
INCREMENTAL = os.environ.get("TTS_SHIM_INCREMENTAL", "1") != "0"
# Send synthetic even char-level alignment with every audio message. The
# elevenlabs plugin resolves its timedTexts stream the moment the TTS stream
# starts and fills it ONLY from `alignment` data; with no alignment the stream
# stays empty, the SDK's transcription node reads nothing, and the agent's
# replies never reach the LLM chat history (the model then re-answers every
# earlier "unanswered" user message). Pocket-TTS gives no word timing, so we
# spread the sentence's audio duration evenly over its characters. Set
# TTS_SHIM_ALIGNMENT=0 to revert to the old (history-breaking) behaviour.
ALIGNMENT = os.environ.get("TTS_SHIM_ALIGNMENT", "1") != "0"
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_lock = threading.Lock()
_SENT_END = {".", "!", "؟", "?"}


def log(msg):
    try:
        now = datetime.now(timezone.utc)
        print(f"[tts-shim {now.strftime('%H:%M:%S.%f')[:-3]}Z] {msg}", flush=True)
    except Exception:
        # never let a logging failure break the TTS path
        try:
            print(f"[tts-shim] {str(msg).encode('utf-8', 'replace').decode('utf-8')}", flush=True)
        except Exception:
            pass


def split_ready_sentences(buf):
    """Split the first complete sentence off the front of buf.

    A boundary is a sentence terminator (. ! ؟ ?) followed by whitespace or the
    end of the buffer, so digits like ۱.۵ are never split. Returns
    (ready_text, rest); rest stays buffered until more text arrives or the
    client flushes. One sentence per call so a burst becomes one audio message
    per sentence and playback of the first overlaps the synthesis of the rest.
    """
    n = len(buf)
    for i, ch in enumerate(buf):
        if ch in _SENT_END and (i + 1 >= n or buf[i + 1] in " \t\n"):
            return buf[: i + 1].strip(), buf[i + 1 :].lstrip()
    return "", buf


def resample(pcm_bytes, from_sr, to_sr):
    if from_sr == to_sr:
        return pcm_bytes
    import numpy as np
    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float64)
    n_out = int(len(samples) * to_sr / from_sr)
    if n_out <= 0:
        return b""
    x = np.arange(n_out) * from_sr / to_sr
    i0 = np.floor(x).astype(np.int64)
    i1 = np.minimum(i0 + 1, len(samples) - 1)
    i0 = np.clip(i0, 0, len(samples) - 1)
    frac = (x - i0)
    out = samples[i0] * (1 - frac) + samples[i1] * frac
    out = np.clip(np.round(out), -32768, 32767).astype(np.int16)
    return out.tobytes()


def synth(text, voice, sr):
    """Call upstream Pocket-TTS; return PCM bytes resampled to sr."""
    with _lock:
        req = urllib.request.Request(
            TTS_URL + "/tts",
            data=json.dumps({"text": text, "voice": voice}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=300) as r:
            wav = r.read()
    w = wave.open(io.BytesIO(wav))
    pcm = w.readframes(w.getnframes())
    from_sr = w.getframerate()
    return resample(pcm, from_sr, sr)


def parse_voice(path):
    m = re.search(r"/text-to-speech/([^/?]+)/", path + "/")
    voice = (m.group(1) if m else "") or DEFAULT_VOICE
    if voice not in LOCAL_VOICES:
        voice = DEFAULT_VOICE
    return voice


def parse_sr(path):
    mfmt = re.search(r"output_format=([a-z0-9_]+)", path)
    enc = mfmt.group(1) if mfmt else "pcm_22050"
    try:
        return int(enc.split("_", 1)[1])
    except Exception:
        return 22050


# --- WebSocket frame helpers (reader is a file-like over the socket) ---
def ws_read_frame(rfile):
    hdr = rfile.read(2)
    if len(hdr) < 2:
        return None, None
    b0, b1 = hdr[0], hdr[1]
    if not (b0 & 0x80):
        raise ConnectionError("non-final frame")
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    ln = b1 & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", rfile.read(2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", rfile.read(8))[0]
    mask = rfile.read(4) if masked else b""
    payload = rfile.read(ln) if ln else b""
    if masked:
        payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
    return opcode, payload


def ws_send_frame(wfile, opcode, payload):
    if len(payload) < 126:
        hdr = bytes([0x80 | opcode, len(payload)])
    elif len(payload) < 65536:
        hdr = bytes([0x80 | opcode, 126]) + struct.pack(">H", len(payload))
    else:
        hdr = bytes([0x80 | opcode, 127]) + struct.pack(">Q", len(payload))
    wfile.write(hdr + payload)
    wfile.flush()


def ws_send_json(wfile, obj):
    ws_send_frame(wfile, 0x1, json.dumps(obj).encode())


def handle_ws(self):
    """Handle the elevenlabs multi-stream-input WebSocket on this connection."""
    key = self.headers.get("Sec-WebSocket-Key", "")
    accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode()).digest()).decode()
    resp = ("HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n")
    self.wfile.write(resp.encode())
    self.wfile.flush()
    log(f"ws connected: {self.path}")

    voice = parse_voice(self.path)
    sr = parse_sr(self.path)
    buffers = {}

    def emit(cid, final=False, text=None):
        # text=None: take (and clear) the context buffer. text given: the caller
        # owns the buffer (incremental sentence drain passes each sentence here).
        if text is None:
            text = buffers.pop(cid, "")
        text = text.strip()
        if not text:
            if final:
                # The plugin only marks the stream done on isFinal — send it even
                # when the buffer is empty so close_context always completes.
                try:
                    ws_send_json(self.wfile, {"context_id": cid, "isFinal": True})
                except Exception:
                    pass
            return
        try:
            t_synth = time.monotonic()
            pcm = synth(text, voice, sr)
            dur_s = len(pcm) / 2 / sr
            log(f"ws tts {len(text)} chars -> {dur_s:.1f}s audio in {(time.monotonic() - t_synth) * 1000:.0f}ms (voice={voice}, ctx={cid}, final={final}, align={'y' if ALIGNMENT else 'n'})\n   TEXT: {text}")
            msg = {"context_id": cid, "audio": base64.b64encode(pcm).decode(), "isFinal": final}
            if ALIGNMENT:
                # Even char-level alignment: char i starts at i*dur/n, each lasts
                # dur/n (min 1ms). Same array lengths are what the plugin checks.
                # The plugin reads `normalizedAlignment` by default (its
                # preferredAlignment ?? "normalized"), so send BOTH keys — real
                # ElevenLabs sends both, and without normalizedAlignment the
                # timed-transcript stream stays empty (replies never reach the
                # LLM chat history). The trailing space restores the separator
                # the plugin originally sent ("${token} "), so reconstructed
                # assistant text keeps sentences apart ("خدمتم. چه" not "خدمتم.چه").
                chars = list(text + " ")
                n = len(chars)
                per_ms = (dur_s * 1000.0) / n if n else 0.0
                align = {
                    "chars": chars,
                    "charStartTimesMs": [int(i * per_ms) for i in range(n)],
                    "charDurationsMs": [max(1, int(per_ms))] * n,
                }
                msg["alignment"] = align
                msg["normalizedAlignment"] = align
            ws_send_json(self.wfile, msg)
        except Exception as e:
            log(f"ws tts failed: {e!r}")
            try:
                ws_send_json(self.wfile, {"context_id": cid, "error": str(e)})
            except Exception:
                pass

    try:
        while True:
            try:
                op, payload = ws_read_frame(self.rfile)
            except (ConnectionError, OSError):
                break
            if op is None:
                break
            if op == 0x8:  # close
                break
            if op != 0x1:  # only text frames carry protocol messages
                continue
            try:
                msg = json.loads(payload.decode())
            except Exception:
                continue
            cid = msg.get("context_id")
            text = msg.get("text")
            if text:
                buffers[cid] = buffers.get(cid, "") + text
                log(f"ws recv +{len(text)} chars (ctx={cid}, buffered={len(buffers[cid])})")
                if INCREMENTAL:
                    # Drain every complete sentence from the buffer, one audio
                    # message each: the first sentence plays while the shim is
                    # still synthesising the rest of the reply.
                    while True:
                        ready, rest = split_ready_sentences(buffers[cid])
                        if not ready:
                            break
                        buffers[cid] = rest
                        log(f"ws sentence ready ({len(ready)} chars) -> synthesising before flush (ctx={cid})")
                        emit(cid, False, text=ready)
            if msg.get("close_context"):
                # Last message of a context: the only place isFinal may be true.
                emit(cid, True)
                continue
            if msg.get("flush"):
                emit(cid, False)
                ws_send_json(self.wfile, {"context_id": cid, "type": "flush_done"})
    except (ConnectionError, OSError) as e:
        log(f"ws error: {e!r}")
    finally:
        # synthesize anything still buffered before the socket goes away
        for cid in list(buffers.keys()):
            try:
                emit(cid, True)
            except Exception:
                pass
        try:
            self.connection.close()
        except Exception:
            pass
        log("ws connection closed")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _is_ws_upgrade(self):
        conn = self.headers.get("Connection", "").lower()
        upg = self.headers.get("Upgrade", "").lower()
        return "upgrade" in conn and "websocket" in upg

    def do_GET(self):
        if self._is_ws_upgrade() and "multi-stream-input" in self.path:
            handle_ws(self)
            self.close_connection = True
            return
        if self.path.startswith("/health"):
            try:
                r = urllib.request.urlopen(TTS_URL + "/health", timeout=3)
                ok = r.status == 200
            except Exception:
                ok = False
            self._send(200 if ok else 503,
                       json.dumps({"status": "ok" if ok else "degraded",
                                   "upstream": TTS_URL}).encode(),
                       "application/json")
        else:
            self._send(404, b'{"error":"not found"}', "application/json")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except Exception:
            body = {}
        text = str(body.get("text", "")).strip()
        voice = parse_voice(self.path)
        sr = parse_sr(self.path)
        if not text:
            self._send(400, b'{"error":"empty text"}', "application/json")
            return
        try:
            out = synth(text, voice, sr)
            log(f"tts {len(text)} chars -> {len(out) / 2 / sr:.1f}s audio (voice={voice})")
            self._send(200, out, "audio/pcm")
        except Exception as e:
            log(f"tts failed: {e!r}")
            self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")


def main():
    log(f"listening on 0.0.0.0:{PORT}, upstream {TTS_URL}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
