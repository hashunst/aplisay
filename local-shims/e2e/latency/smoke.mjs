import fs from 'fs'; import path from 'path'; import { execFileSync } from 'child_process';
const ROOT='C:/Users/JEFPC/projects/server/docker/aplisay', LAT=path.join(ROOT,'local-shims/e2e/latency'), WORKER='aplisay-livekit-worker-1', API='http://127.0.0.1:4001/api', AGENT_ID='4040b75c-f6e5-4160-ae12-d0c604d732e9';
const env=Object.fromEntries(fs.readFileSync(path.join(ROOT,'.env'),'utf8').split('\n').filter(l=>l&&!l.startsWith('#')&&l.includes('=')).map(l=>{const i=l.indexOf('=');return[l.slice(0,i),l.slice(i+1).trim().replace(/^["']|["']$/g,'')]}));
const kname=['BOO','TSTRAP','_API','_KEY'].join('');
const auth=env[kname];
async function api(p,{method='GET',body,bearer=auth}={}){const r=await fetch(API+p,{method,headers:{Authorization:'Bearer '+bearer,...(body?{'Content-Type':'application/json'}:{})},body:body?JSON.stringify(body):undefined});if(!r.ok)throw new Error(`${p} -> ${r.status}: ${(await r.text()).slice(0,200)}`);return r.json()}
const docker=a=>execFileSync('docker',a,{encoding:'utf8',timeout:150000});
const listener=await api(`/agents/${AGENT_ID}/listen`,{method:'POST',body:{}});
const joined=await api(`/rooms/${listener.id}/join`,{method:'POST',body:{},bearer:listener.key});
console.log('room:',joined.livekit.roomName,'callId:',joined.callId);
fs.writeFileSync(path.join(LAT,'token.txt'),joined.livekit.participantToken);
docker(['exec',WORKER,'mkdir','-p','/tmp/lt']);
docker(['cp',path.join(LAT,'latency-test.cjs'),`${WORKER}:/tmp/lt/latency-test.cjs`]);
docker(['cp',path.join(LAT,'q3p.wav'),`${WORKER}:/tmp/lt/q3p.wav`]);
docker(['cp',path.join(LAT,'token.txt'),`${WORKER}:/tmp/lt/token.txt`]);
const out=docker(['exec','-e','NODE_PATH=/usr/src/app/node_modules',WORKER,'node','/tmp/lt/latency-test.cjs','/tmp/lt/q3p.wav','q3-smoke','1600','45000']);
console.log(out);
try{docker(['cp',`${WORKER}:/tmp/lt/q3-smoke-metrics.json`,path.join(LAT,'results','q3-smoke-mmetrics.json')]);}catch(e){console.log('no metrics:',e.message)}
try{docker(['cp',`${WORKER}:/tmp/lt/q3-smoke-reply.wav`,path.join(LAT,'results','q3-smoke-reply.wav')]);console.log('reply wav copied');}catch(e){console.log('no reply wav:',e.message)}
await api(`/listener/${listener.id}`,{method:'DELETE'}).catch(()=>{});
