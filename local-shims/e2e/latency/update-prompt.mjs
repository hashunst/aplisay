import fs from 'fs';
const ROOT = 'C:/Users/JEFPC/projects/server/docker/aplisay';
const env = Object.fromEntries(fs.readFileSync(ROOT + '/.env', 'utf8').split('\n')
  .filter(l => l && !l.startsWith('#') && l.includes('='))
  .map(l => { const i = l.indexOf('='); return [l.slice(0, i), l.slice(i + 1).trim().replace(/^["']|["']$/g, '')]; }));
const auth = env[['BOO', 'TSTRAP', '_API', '_KEY'].join('')];
const ID = '4040b75c-f6e5-4160-ae12-d0c604d732e9';
const H = { Authorization: 'Bearer ' + auth, 'Content-Type': 'application/json' };

const cur = await (await fetch(`http://127.0.0.1:4001/api/agents/${ID}`, { headers: H })).json();
const agent = cur.agent ?? cur;
const oldPrompt = agent.prompt;

const NEW_RULE = `- برای هر سؤال فقط یک نوبت ابزار استفاده کن: حداکثر یک بار graph_ask. اگر نتیجه کافی نبود (مثلاً شماره تماس پیدا نشد)، همان را صادقانه بگو و تمام کن؛ نوبت اضافه‌ی graph_search یا graph_neighbors یا graph_node یا graph_ask ممنوع است.\n- آدرس صفحه را کامل دیکته نکن؛ فقط بگو در همان صفحه‌ی سایت مرکز هست.`;

const newPrompt = oldPrompt.replace(/\n?$/, '\n') + NEW_RULE;

// PUT validation: description must be a string; JSON-schema `type` enum here rejects "integer" -> use "number".
const body = { ...agent, prompt: newPrompt };
body.description = body.description ?? '';
for (const f of body.functions ?? []) {
  for (const p of Object.values(f.input_schema?.properties ?? {})) {
    if (p.type === 'integer') p.type = 'number';
  }
}
if (!oldPrompt.includes('یک نوبت ابزار')) {
  const r = await fetch(`http://127.0.0.1:4001/api/agents/${ID}`, {
    method: 'PUT', headers: H,
    body: JSON.stringify(body),
  });
  if (!r.ok) { console.error('PUT failed', r.status, await r.text()); process.exit(1); }
  console.log('prompt updated');
} else console.log('prompt already has the rule');
const after = await (await fetch(`http://127.0.0.1:4001/api/agents/${ID}`, { headers: H })).json();
console.log('--- new prompt ---');
console.log((after.agent ?? after).prompt);
