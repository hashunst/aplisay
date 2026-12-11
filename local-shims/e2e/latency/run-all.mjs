// Orchestrator: for each question x 3 iterations, create a fresh WebRTC listener+room,
// run latency-test.cjs inside the livekit worker container, collect metrics.
import fs from 'fs';
import path from 'path';
import { execFileSync } from 'child_process';

const ROOT = 'C:/Users/JEFPC/projects/server/docker/aplisay';
const LAT = path.join(ROOT, 'local-shims/e2e/latency');
const AGENT_ID = '4040b75c-f6e5-4160-ae12-d0c604d732e9'; // حامی — دستیار صوتی
const WORKER = 'aplisay-livekit-worker-1';
const API = 'http://127.0.0.1:4001/api';

const env = Object.fromEntries(fs.readFileSync(path.join(ROOT, '.env'), 'utf8').split('\n')
  .filter(l => l && !l.startsWith('#') && l.includes('='))
  .map(l => { const i = l.indexOf('='); return [l.slice(0, i), l.slice(i + 1).trim().replace(/^["']|["']$/g, '')]; }));
const auth0 = env[['BOO','TSTRAP','_API','_KEY'].join('')];
const auth = auth0;

const QUESTIONS = [
  { id: 'q1', text: 'خدمات مرکز در مورد سلامت چیست', speechEnd: 3220 },  // 400 lead + 2820 speech
  { id: 'q2', text: 'شماره تماس در مورد بیمه', speechEnd: 2380 },        // 400 + 1980
  { id: 'q3', text: 'اسمت چیه', speechEnd: 1600 },                       // 400 + 1200
];
const ITERS = 3;
const MAX_WAIT = 60000;

async function api(pathname, { method = 'GET', body, bearer = auth } = {}) {
  const r = await fetch(API + pathname, {
    method,
    headers: { Authorization: 'Bearer ' + bearer, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error(`${method} ${pathname} -> ${r.status}: ${(await r.text()).slice(0, 200)}`);
  return r.json();
}

function docker(args) {
  return execFileSync('docker', args, { encoding: 'utf8', timeout: 120000 });
}

const results = [];
fs.mkdirSync(path.join(LAT, 'results'), { recursive: true });
docker(['exec', WORKER, 'mkdir', '-p', '/tmp/lt']);

const overallStart = Date.now();
for (const q of QUESTIONS) {
  for (let it = 1; it <= ITERS; it++) {
    const label = `${q.id}-iter${it}`;
    const tRun = Date.now();
    console.log(`\n=== ${label}: "${q.text}" ===`);
    try {
      const listener = await api(`/agents/${AGENT_ID}/listen`, { method: 'POST', body: {} });
      const joined = await api(`/rooms/${listener.id}/join`, { method: 'POST', body: {}, bearer: listener.key });
      const callId = joined.callId;
      console.log(`room ready (callId=${callId})`);
      // stage files into the worker
      fs.writeFileSync(path.join(LAT, 'token.txt'), joined.livekit.participantToken);
      docker(['cp', path.join(LAT, 'latency-test.cjs'), `${WORKER}:/tmp/lt/latency-test.cjs`]);
      docker(['cp', path.join(LAT, q.id + 'p.wav'), `${WORKER}:/tmp/lt/${q.id}p.wav`]);
      docker(['cp', path.join(LAT, 'token.txt'), `${WORKER}:/tmp/lt/token.txt`]);
      const out = docker(['exec', '-e', `NODE_PATH=/usr/src/app/node_modules`, WORKER,
        'node', '/tmp/lt/latency-test.cjs', `/tmp/lt/${q.id}p.wav`, label, String(q.speechEnd), String(MAX_WAIT)]);
      console.log(out.trim().split('\n').slice(-3).join('\n'));
      // collect results
      docker(['cp', `${WORKER}:/tmp/lt/${label}-metrics.json`, path.join(LAT, 'results', `${label}-metrics.json`)]);
      try { docker(['cp', `${WORKER}:/tmp/lt/${label}-reply.wav`, path.join(LAT, 'results', `${label}-reply.wav`)]); } catch {}
      const metrics = JSON.parse(fs.readFileSync(path.join(LAT, 'results', `${label}-metrics.json`), 'utf8'));
      results.push({ label, question: q.text, callId, wallMs: Date.now() - tRun, ...metrics });
      await api(`/listener/${listener.id}`, { method: 'DELETE' }).catch(() => {});
    } catch (e) {
      console.error(`FAILED ${label}: ${e.message}`);
      results.push({ label, question: q.text, error: e.message });
    }
    await new Promise(r => setTimeout(r, 2000));
  }
}

fs.writeFileSync(path.join(LAT, 'results', 'summary.json'),
  JSON.stringify({ overallStartIso: new Date(overallStart).toISOString(), results }, null, 1));
console.log('\n==== SUMMARY ====');
for (const r of results) {
  if (r.error) { console.log(`${r.label}: ERROR ${r.error}`); continue; }
  console.log(`${r.label}: firstVoice=${r.firstVoiceLatencyMs ?? '—'}ms replyEnd=${r.replyEndMs ?? '—'}ms segs=${r.replySegments ?? 0} callId=${r.callId}`);
}
console.log(`total wall: ${((Date.now() - overallStart) / 1000).toFixed(0)}s`);
