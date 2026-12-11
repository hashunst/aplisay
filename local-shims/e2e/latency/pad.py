import wave, numpy as np, os, json
d = os.path.dirname(os.path.abspath(__file__))
info = {}
for name in ("q1","q2","q3"):
    w = wave.open(os.path.join(d, name+".wav"))
    sr = w.getframerate(); pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    speech = len(pcm)/sr
    lead = np.zeros(int(0.4*sr), dtype=np.int16); tail = np.zeros(int(1.0*sr), dtype=np.int16)
    out = np.concatenate([lead, pcm, tail])
    p = os.path.join(d, name+"p.wav")
    ow = wave.open(p,"wb"); ow.setnchannels(1); ow.setsampwidth(2); ow.setframerate(sr)
    ow.writeframes(out.tobytes()); ow.close()
    info[name] = {"padded": p, "total_s": round(len(out)/sr,2), "speech_s": round(speech,2)}
    print(name, info[name])
json.dump(info, open(os.path.join(d,"qinfo.json"),"w"))
