#!/usr/bin/env python3
"""WS test client for the STT shim — sends a TTS wav split into two utterances."""
import base64
import hashlib
import json
import os
import socket
import struct
import time
import urllib.request

import numpy as np
import sys
import wave
import io

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HOST, PORT = "192.168.1.110", 8103
TTS_URL = "http://127.0.0.1:8101"

def ws_connect():
    s = socket.create_connection((HOST, PORT), timeout=10)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET /v1/listen?model=nova-3&language=fa&interim_results=true&encoding=linear16&sample_rate=16000 HTTP/1.1\r\n"
           f"Host: {HOST}:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
           f"Sec-WebSocket-Key: {key}\r\nAuthorization: Token test\r\n\r\n").encode()
    s.sendall(req)
    resp = b""
    while b"\r\n\r\n" not in resp:
        resp += s.recv(4096)
    assert b"101" in resp.split(b"\r\n")[0], resp
    return s

def _send_frame(s, opcode, payload):
    hdr = bytes([0x80 | opcode])
    mask = os.urandom(4)
    ln = len(payload)
    if ln < 126:
        hdr += bytes([0x80 | ln])
    elif ln < 65536:
        hdr += bytes([0x80 | 126]) + struct.pack(">H", ln)
    else:
        hdr += bytes([0x80 | 127]) + struct.pack(">Q", ln)
    hdr += mask
    s.sendall(hdr + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))

def recv_msg(s, timeout=30):
    s.settimeout(timeout)
    b0, b1 = s.recv(2)
    masked = b1 & 0x80
    ln = b1 & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", s.recv(2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", s.recv(8))[0]
    mask = s.recv(4) if masked else b""
    payload = b""
    while len(payload) < ln:
        payload += s.recv(ln - len(payload))
    if masked:
        payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
    return (b0 & 0x0F), payload

def main():
    # 1) make TTS audio (24k wav)
    req = urllib.request.Request(
        TTS_URL + "/tts",
        data=json.dumps({"text": "در این جلسه تصمیم گرفتیم پروژه را با اولویت بالا پیش ببریم. هم چنین مقرر شد گزارش هفتگی هر پنجشنبه ارائه شود.", "voice": "voice1"}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        wav = r.read()
    w = wave.open(io.BytesIO(wav))
    pcm24 = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    n_out = int(len(pcm24) * 16000 / 24000)
    x = np.arange(n_out) * 24000 / 16000
    i0 = np.clip(np.floor(x).astype(np.int64), 0, len(pcm24) - 1)
    i1 = np.clip(i0 + 1, 0, len(pcm24) - 1)
    frac = (x - i0)
    pcm16 = (pcm24[i0] * (1 - frac) + pcm24[i1] * frac).round().astype(np.int16)
    pcm_bytes = pcm16.tobytes()
    half = len(pcm_bytes) // 2
    print(f"audio: {len(pcm_bytes) / 2 / 16000:.1f}s, half={half} bytes")

    s = ws_connect()
    print("ws connected")

    def send_audio(chunk):
        _send_frame(s, 0x2, chunk)

    # utterance 1: first half, frame by frame (100ms each)
    frame = 3200  # 1600 samples * 2 bytes
    n_frames = half // frame
    print("sending utterance 1 ...")
    for i in range(n_frames):
        send_audio(pcm_bytes[i * frame:(i + 1) * frame])
        time.sleep(0.02)  # faster than realtime; endpointing uses arrival gaps
    time.sleep(1.0)  # silence gap -> endpoint
    print("sending utterance 2 ...")
    for i in range(n_frames):
        send_audio(pcm_bytes[half + i * frame:half + (i + 1) * frame])
        time.sleep(0.02)
    _send_frame(s, 0x1, json.dumps({"type": "Finalize"}).encode())
    time.sleep(0.3)
    _send_frame(s, 0x1, json.dumps({"type": "CloseStream"}).encode())
    print("sent CloseStream, reading ...")
    end = time.time() + 45
    while time.time() < end:
        try:
            op, payload = recv_msg(s, timeout=45)
        except Exception as e:
            print("read end:", e)
            break
        if op == 0x1:
            j = json.loads(payload.decode())
            if j.get("type") == "Results":
                print(f"RESULTS speech_final={j.get('speech_final')} text={j['channel']['alternatives'][0]['transcript']}")
            else:
                print(f"MSG {j.get('type')}")
        elif op == 0x8:
            print("closed by server")
            break

if __name__ == "__main__":
    main()
