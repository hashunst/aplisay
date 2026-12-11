import json, urllib.request, wave, io, sys, os
try:
    import numpy as np
except ImportError:
    np = None

texts = [
    ("q1", "خدمات مرکز در مورد سلامت چیست"),
    ("q2", "شماره تماس در مورد بیمه"),
    ("q3", "اسمت چیه"),
]
outdir = os.path.dirname(os.path.abspath(__file__))
for name, text in texts:
    req = urllib.request.Request("http://127.0.0.1:8101/tts",
        data=json.dumps({"text": text, "voice": "voice1"}).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    wav = urllib.request.urlopen(req, timeout=120).read()
    w = wave.open(io.BytesIO(wav))
    sr_in, n = w.getframerate(), w.getnframes()
    pcm = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float64)
    # to mono
    if w.getnchannels() == 2:
        pcm = pcm.reshape(-1, 2).mean(axis=1)
    # resample to 16k
    sr_out = 16000
    x = np.arange(int(len(pcm) * sr_out / sr_in)) * sr_in / sr_out
    i0 = np.floor(x).astype(np.int64); frac = x - i0
    out = np.clip(np.round(pcm[i0] * (1 - frac) + np.append(pcm[-1:], pcm[:-1])[i0] * frac), -32768, 32767).astype(np.int16)
    path = os.path.join(outdir, name + ".wav")
    ow = wave.open(path, "wb")
    ow.setnchannels(1); ow.setsampwidth(2); ow.setframerate(sr_out)
    ow.writeframes(out.tobytes()); ow.close()
    print(f"{name}: {len(text)} chars -> {path} ({len(out)/sr_out:.2f}s @16k)")
