import fs from 'fs';
const env = Object.fromEntries(fs.readFileSync('.env','utf8').split('\n')
  .filter(l=>l&&!l.startsWith('#')&&l.includes('=')).map(l=>{const i=l.indexOf('=');return [l.slice(0,i),l.slice(i+1).trim().replace(/^["']|["']$/g,'')]}));
const r = await fetch('http://127.0.0.1:4001/api/agents',{headers:{Authorization:'Bearer '+env.BOOTSTRAP_API_KEY}});
console.log(JSON.stringify(await r.json(),null,1).slice(0,2500));
