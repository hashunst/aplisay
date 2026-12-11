#!/usr/bin/env python3
# Synthesize a Persian test phrase via the local tts-shim (run INSIDE the
# docker network, e.g. via `docker exec aplisay-tts-shim python /tmp/synth_test.py`).
# Saves raw 16-bit PCM @ 16000 Hz mono to /tmp/test16k.pcm  (what STT expects:
# encoding=linear16, sample_rate=16000, channels=1).
import json, urllib.request, sys

PHRASE = "خب شعر علی ای همای رحمت رو بخون"  # the exact phrase from the slow call
URL = "http://localhost:8105/?output_format=pcm_16000"  # tts-shim one-shot, 16 kHz

body = json.dumps({"text": PHRASE}).encode("utf-8")
req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=120) as r:
    pcm = r.read()

with open("/tmp/test16k.pcm", "wb") as f:
    f.write(pcm)

dur = len(pcm) / 2 / 16000.0
print(f"phrase: {PHRASE}")
print(f"pcm bytes: {len(pcm)}  ->  {dur:.2f}s @ 16000 Hz mono 16-bit")
print("saved /tmp/test16k.pcm")