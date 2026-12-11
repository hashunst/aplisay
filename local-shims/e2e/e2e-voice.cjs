const rt = require('@livekit/rtc-node');
const fs = require('fs');

function readWav(path) {
  const buf = fs.readFileSync(path);
  // RIFF/WAVE parse: find 'data' chunk
  let i = 12; // skip RIFF..size+WAVE
  let dataOff = 0, dataLen = 0, sr = 16000, ch = 1;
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
function writeWav(path, chunks, sr) {
  const total = chunks.reduce((a, c) => a + c.length, 0);
  const out = Buffer.alloc(44 + total * 2);
  out.write('RIFF', 0); out.writeUInt32LE(36 + total * 2, 4); out.write('WAVE', 8);
  out.write('fmt ', 12); out.writeUInt32LE(16, 16); out.writeUInt16LE(1, 20);
  out.writeUInt16LE(1, 22); out.writeUInt32LE(sr, 24); out.writeUInt32LE(sr * 2, 28);
  out.writeUInt16LE(2, 32); out.writeUInt16LE(16, 34);
  out.write('data', 36); out.writeUInt32LE(total * 2, 40);
  let o = 44; for (const c of chunks) { for (let i = 0; i < c.length; i++) out.writeInt16LE(c[i], o); o += 2; }
  fs.writeFileSync(path, out);
  console.log('wrote', path, total * 2, 'bytes PCM', (total / sr).toFixed(2) + 's');
}

const url = 'ws://127.0.0.1:7880';
const token = fs.readFileSync('token.txt', 'utf8').trim();
const room = new rt.Room();
let rec = [], recSR = 0, agentFrames = 0;

function onTrackSubscribed(track, publication, participant) {
  const t = track;
  const kind = t ? t.kind : '?';
  console.log('trackSubscribed: participant=' + (participant && participant.identity) + ' track=' + (t && t.constructor.name) + ' kind=' + kind + ' name=' + (t && t.name));
  const isAudio = t && (t.kind === 1 || t.name === 'roomio_audio' || /audio/i.test(String(t.mimeType)));
  if (t && isAudio && !rec.length) {
    console.log('  -> opening AudioStream on agent audio track');
    const as = new rt.AudioStream(t, { sampleRate: 16000, numChannels: 1 });
    (async () => {
      try {
        for await (const f of as) {
          agentFrames++;
          if (!recSR) recSR = f.sampleRate;
          rec.push(f.data.slice());
          if (agentFrames === 1) console.log('  first agent frame sr=' + f.sampleRate + ' samples=' + f.samplesPerChannel);
          if (agentFrames % 40 === 0) console.log('  agent frames: ' + agentFrames);
        }
        console.log('  agent audio stream ended, total=' + agentFrames);
      } catch (e) { console.error('  audio stream error:', e.message); }
    })();
  }
}
room.on(rt.RoomEvent.TrackSubscribed, onTrackSubscribed);
room.on(rt.RoomEvent.ParticipantConnected, (p) => console.log('participantConnected: ' + p.identity));

const t0 = Date.now();
room.connect(url, token).then(async () => {
  console.log('CONNECTED (' + (Date.now() - t0) + 'ms)');
  const wav = readWav('test16k.wav');
  console.log('test audio: sr=' + wav.sampleRate + ' ch=' + wav.channels + ' samples=' + wav.pcm.length + ' dur=' + (wav.pcm.length / wav.sampleRate).toFixed(2) + 's');
  const src = new rt.AudioSource(wav.sampleRate, wav.channels, 200);
  const track = rt.LocalAudioTrack.createAudioTrack('e2e-mic', src);
  await room.localParticipant.publishTrack(track, { source: rt.TrackSource.SOURCE_MICROPHONE });
  console.log('published local track, pushing frames in real time...');
  const cs = 1600; // 100ms @16k
  for (let i = 0; i < wav.pcm.length; i += cs) {
    const c = wav.pcm.subarray(i, Math.min(i + cs, wav.pcm.length));
    await src.captureFrame(new rt.AudioFrame(new Int16Array(c), wav.sampleRate, wav.channels, c.length));
    await new Promise(r => setTimeout(r, 100));
  }
  console.log('test audio done at +' + (Date.now() - t0) + 'ms');
  await new Promise(r => setTimeout(r, 40000));
  const total = rec.reduce((a, c) => a + c.length, 0);
  console.log('RECORDED agent audio: ' + total + ' samples @' + recSR + 'Hz = ' + (total / recSR).toFixed(2) + 's, chunks=' + rec.length);
  if (total > 0) writeWav('agent_response.wav', rec, recSR);
  await room.disconnect();
  process.exit(0);
}).catch(e => { console.error('ERROR:', e.message, e.stack); process.exit(1); });
