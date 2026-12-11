#!/usr/bin/env python3
"""Time the CURRENT Aplisay STT path (jefbox stt-shim :8103 -> jalse-prod-stt).
Speaks a synthetic Persian clip over the Deepgram WS protocol (same params the
worker uses) and measures:  speech-end -> final transcript  (the post-speech
delay the user actually feels).  Stdlib only.  Run on the Windows host."""
import base64, hashlib, json, os, socket, struct, sys, time, uuid
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HOST = os.environ.get("STT_HOST", "192.168.1.110")
PORT = int(os.environ.get("STT_PORT", "8103"))
PCM = os.environ.get("PCM", os.path.join(os.path.dirname(__file__), "test16k.pcm"))
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
# exact params the worker sends (captured from stt-relay log during the call)
QS = ("model=nova-3&punctuate=true&smart_format=true&dictation=false&diarize=false"
      "&numerals=false&no_delay=true&interim_results=true&encoding=linear16"
      "&vad_events=true&sample_rate=16000&channels=1&endpointing=25"
      "&filler_words=false&profanity_filter=false&language=fa&mip_opt_out=false")
PATH = "/v1/listen?" + QS

def log(m): print(m, flush=True)

def recv_exact(s, n):
    b = b""
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c: raise ConnectionError("closed")
        b += c
    return b

def send_masked(s, op, payload):
    mask = os.urandom(4)
    n = len(payload)
    if n < 126: hdr = bytes([0x80 | op, 0x80 | n])
    elif n < 65536: hdr = bytes([0x80 | op, 0x80 | 126]) + struct.pack(">H", n)
    else: hdr = bytes([0x80 | op, 0x80 | 127]) + struct.pack(">Q", n)
    hdr += mask
    s.sendall(hdr + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))

def read_frame(s):
    b0, b1 = recv_exact(s, 2)
    op = b0 & 0x0F; masked = bool(b1 & 0x80); ln = b1 & 0x7F
    if ln == 126: ln = struct.unpack(">H", recv_exact(s, 2))[0]
    elif ln == 127: ln = struct.unpack(">Q", recv_exact(s, 8))[0]
    mask = recv_exact(s, 4) if masked else b""
    pl = recv_exact(s, ln) if ln else b""
    if masked: pl = bytes(c ^ mask[i % 4] for i, c in enumerate(pl))
    return op, pl

def main():
    pcm = open(PCM, "rb").read()
    log(f"clip: {len(pcm)} bytes = {len(pcm)/2/16000:.2f}s")
    s = socket.create_connection((HOST, PORT), timeout=10)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET {PATH} HTTP/1.1\r\nHost: {HOST}:{PORT}\r\nUpgrade: websocket\r\n"
           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
           f"Sec-WebSocket-Version: 13\r\n\r\n").encode()
    s.sendall(req)
    resp = b""
    while b"\r\n\r\n" not in resp:
        c = s.recv(4096)
        if not c: raise ConnectionError("no handshake")
        resp += c
    status = resp.split(b"\r\n")[0].decode(errors="replace")
    log(f"handshake: {status}")
    if b" 101" not in resp.split(b"\r\n")[0]:
        log("HANDSHAKE FAILED"); return

    # send speech in 20ms chunks (640 bytes), as fast as the socket takes them
    CH = 640
    t0 = time.perf_counter()
    t_speech_end = None
    for i in range(0, len(pcm), CH):
        send_masked(s, 0x2, pcm[i:i+CH])
        t_speech_end = time.perf_counter()
    # a little trailing silence, then CloseStream to force the final
    sil = b"\x00\x00" * (16000 * 3 // 100)  # ~300 ms? -> 3 chars; recompute below
    sil = b"\x00\x00" * int(16000 * 0.3)      # 300 ms of silence
    for i in range(0, len(sil), CH):
        send_masked(s, 0x2, sil[i:i+CH])
    send_masked(s, 0x1, json.dumps({"type": "CloseStream"}).encode())
    log(f"sent all audio; speech-end at +{(t_speech_end - t0)*1000:.0f}ms")

    s.settimeout(12)
    finals, interims = [], []
    t_final = None
    try:
        while True:
            op, pl = read_frame(s)
            if op == 0x8: break
            if op not in (0x1, 0x2): continue
            try: o = json.loads(pl)
            except Exception: continue
            typ = o.get("type", "")
            ch = (o.get("channel") or {}).get("alternatives") or []
            txt = ch[0].get("transcript", "") if ch else ""
            isf = o.get("is_final", False) or o.get("speech_final", False)
            ts = (time.perf_counter() - t0) * 1000
            if txt:
                if isf:
                    finals.append(txt)
                    if t_final is None: t_final = time.perf_counter()
                    log(f"  [{ts:7.0f}ms] FINAL: {txt!r}")
                else:
                    interims.append((ts, txt))
            if typ in ("CloseStream", "metadata") and isf:
                if t_final is None: t_final = time.perf_counter()
    except socket.timeout:
        log("  (read timeout)")
    except ConnectionError:
        pass

    log("=" * 50)
    log(f"interim results: {len(interims)}")
    for ts, t in interims[-4:]:
        log(f"  [{ts:7.0f}ms] interim: {t!r}")
    if t_final:
        post = (t_final - t_speech_end) * 1000
        total = (t_final - t0) * 1000
        log(f"POST-SPEECH delay (speech-end -> final): {post:.0f} ms")
        log(f"TOTAL (first byte -> final):            {total:.0f} ms")
        log(f"final transcript: {' | '.join(finals)!r}")
    else:
        log("NO FINAL RESULT received within timeout")

if __name__ == "__main__":
    main()