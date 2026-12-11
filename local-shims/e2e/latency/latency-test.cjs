// Latency-measured E2E voice test — runs INSIDE the livekit worker container.
// Usage: NODE_PATH=/usr/src/app/node_modules node /tmp/lt/latency-test.cjs <wav> <label> <speechEndOffsetMs> <maxWaitMs>
const rt = require('@livekit/rtc-node');
const fs = require('fs');

const [wavPath, label, offArg, maxWaitArg] = process.argv.slice(2);
const SPEECH_END_OFFSET = parseInt(offArg || '0', 10);
const MAX_WAIT = parseInt(maxWaitArg || '45000', 10);
const OUT_DIR = '/tmp/lt';
const RMS_TH = 250; // int16 amplitude threshold for "speech"

function readWav(path) {
  const buf = fs.readFileSync(path);
  let i = 12, dataOff = 0, dataLen = 0, sr = 16000, ch = 1;
  while (i + 8 <= buf.length) {
    const id = buf.toString('ascii', i, i + 4);
    const sz = buf.readUInt32LE(i + 4);
    if (id === 'fmt ') { ch = buf.readUInt16LE(i + 10); sr = buf.readUInt32LE(i + 12); }
    if (id === 'data') { dataOff = i + 8; dataLen = sz; break; }
    i += 8 + sz + (sz % 2);
  }
  const pcm = new Int16Array(buf.buffer, buf.byteOffset + dataOff, Math.floor(dataLen / 2));
  return { pcm, sampleRate: sr, channels: ch };
}
function writeWav(path, dataChunks, sr) {
  const total = dataChunks.reduce((a, c) => a + c.length, 0);
  const out = Buffer.alloc(44 + total * 2);
  out.write('RIFF', 0); out.writeUInt32LE(36 + total * 2, 4); out.write('WAVE', 8);
  out.write('fmt ', 12); out.writeUInt32LE(16, 16); out.writeUInt16LE(1, 20);
  out.writeUInt16LE(1, 22); out.writeUInt32LE(sr, 24); out.writeUInt32LE(sr * 2, 28);
  out.writeUInt16LE(2, 32); out.writeUInt16LE(16, 34);
  out.write('data', 36); out.writeUInt32LE(total * 2, 40);
  let o = 44; for (const c of dataChunks) { for (let i = 0; i < c.length; i++) out.writeInt16LE(c[i], o); o += 2; }
  fs.writeFileSync(path, out);
}
function rms(d) {
  let s = 0; for (let i = 0; i < d.length; i++) s += d[i] * d[i];
  return Math.sqrt(s / d.length);
}

const url = 'ws://127.0.0.1:7880';
const token = fs.readFileSync(OUT_DIR + '/token.txt', 'utf8').trim();
const room = new rt.Room();
const frames = []; // {t, rms, data}
let recSR = 16000;
let subscribed = false;
const T0 = Date.now();

room.on(rt.RoomEvent.TrackSubscribed, (track, pub, part) => {
  const isAudio = track && (track.kind === 1 || /audio/i.test(String(track.mimeType)) || track.name === 'roomio_audio');
  if (track && isAudio && !subscribed) {
    subscribed = true;
    const as = new rt.AudioStream(track, { sampleRate: 16000, numChannels: 1 });
    (async () => {
      try {
        for await (const f of as) {
          if (!recSR) recSR = f.sampleRate;
          const data = f.data.slice();
          frames.push({ t: Date.now(), rms: rms(data), data });
        }
      } catch (e) { console.error('audio stream error:', e.message); }
    })();
  }
});

room.connect(url, token).then(async () => {
  const connectMs = Date.now() - T0;
  console.log(`CONNECTED in ${connectMs}ms`);
  const wav = readWav(wavPath);
  console.log(`user audio: sr=${wav.sampleRate} dur=${(wav.pcm.length / wav.sampleRate).toFixed(2)}s`);
  const src = new rt.AudioSource(wav.sampleRate, wav.channels, 200);
  const track = rt.LocalAudioTrack.createAudioTrack('lat-mic', src);
  await room.localParticipant.publishTrack(track, { source: rt.TrackSource.SOURCE_MICROPHONE });
  const cs = 1600;
  const pushStart = Date.now();
  for (let i = 0; i < wav.pcm.length; i += cs) {
    const c = wav.pcm.subarray(i, Math.min(i + cs, wav.pcm.length));
    await src.captureFrame(new rt.AudioFrame(new Int16Array(c), wav.sampleRate, wav.channels, c.length));
    await new Promise(r => setTimeout(r, 100));
  }
  const pushEnd = Date.now();
  const speechEndWall = pushStart + SPEECH_END_OFFSET;
  console.log(`push done at +${pushEnd - T0}ms; speech ended at +${speechEndWall - T0}ms`);

  const waitStart = Date.now();
  while (Date.now() - waitStart < MAX_WAIT) {
    await new Promise(r => setTimeout(r, 500));
    const loud = frames.filter(f => f.t >= speechEndWall - 200 && f.rms > RMS_TH);
    if (loud.length && Date.now() - loud[loud.length - 1].t > 3000) break;
  }

  const loud = frames.filter(f => f.rms > RMS_TH);
  const metrics = {
    label, connectMs, rmsTh: RMS_TH,
    t0EpochMs: T0,
    speechEndEpochMs: speechEndWall,
    pushEndOffsetMs: pushEnd - T0, speechEndOffsetWallMs: speechEndWall - T0,
    loudFrames: loud.length,
  };
  const pre = loud.filter(f => f.t < speechEndWall - 200);
  const post = loud.filter(f => f.t >= speechEndWall - 200);
  if (pre.length) {
    metrics.preUserSpeech = { frames: pre.length, ms: pre[pre.length - 1].t - pre[0].t, firstOffsetMs: pre[0].t - T0 };
  }
  if (post.length) {
    const segs = []; let s = [post[0]];
    for (let i = 1; i < post.length; i++) {
      if (post[i].t - post[i - 1].t > 800) { segs.push(s); s = [post[i]]; } else s.push(post[i]);
    }
    segs.push(s);
    metrics.replySegments = segs.length;
    metrics.firstVoiceLatencyMs = post[0].t - speechEndWall;
    metrics.firstVoiceLatencyFromPushEndMs = post[0].t - pushEnd;
    metrics.speechStarts = segs.map((g, i) => ({
      seg: i + 1,
      startOffsetMs: g[0].t - speechEndWall,
      durMs: g[g.length - 1].t - g[0].t + 20,
      gapBeforeMs: i === 0 ? null : g[0].t - segs[i - 1][segs[i - 1].length - 1].t,
    }));
    metrics.replyEndMs = post[post.length - 1].t - speechEndWall;
    metrics.totalReplyAudioMs = segs.reduce((a, g) => a + (g[g.length - 1].t - g[0].t) + 20, 0);
    // reply wav: from first loud post-user frame to last loud frame (+0.3s tail)
    const startIdx = frames.indexOf(post[0]);
    let endIdx = frames.length - 1;
    while (endIdx > startIdx && frames[endIdx].rms <= RMS_TH) endIdx--;
    const tail = Math.min(15, frames.length - 1 - endIdx);
    writeWav(`${OUT_DIR}/${label}-reply.wav`, frames.slice(startIdx, endIdx + 1 + tail).map(f => f.data), recSR);
  } else {
    metrics.noReply = true;
  }
  fs.writeFileSync(`${OUT_DIR}/${label}-metrics.json`, JSON.stringify(metrics, null, 1));
  console.log('METRICS ' + JSON.stringify(metrics));
  await room.disconnect();
  process.exit(0);
}).catch(e => { console.error('ERROR:', e.message); process.exit(1); });
