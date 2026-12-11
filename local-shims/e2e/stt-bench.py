#!/usr/bin/env python3
"""STT benchmark: POST a WAV to a /transcribe endpoint; report wall time + transcript.

Usage: python3 stt-bench.py <wav-path> <transcribe-url>
"""
import sys
import time
import json
import urllib.request

if len(sys.argv) != 3:
    print("usage: stt-bench.py <wav> <url>")
    sys.exit(2)

wav, url = sys.argv[1], sys.argv[2]
data = open(wav, "rb").read()
t = time.time()
req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/wav"})
j = json.loads(urllib.request.urlopen(req, timeout=300).read())
wall = time.time() - t
print(f"endpoint   : {url}")
print(f"client wall: {wall:.2f}s | server wall_s: {j.get('wall_s')} | audio duration_s: {j.get('duration_s')}")
print(f"transcript : {j.get('text')!r}")