import json, subprocess, re, sys
from datetime import datetime, timezone
from statistics import mean

ROOT = 'C:/Users/JEFPC/projects/server/docker/aplisay'
summary = json.load(open(ROOT + '/local-shims/e2e/latency/results/summary.json', encoding='utf-8'))
res = {r['label']: r for r in summary['results']}
ids = "','".join(r['callId'] for r in summary['results'])
sql = f"""SELECT t.call_id, t.type, to_char(t.created_at at time zone 'UTC','YYYY-MM-DD HH24:MI:SS.MS') AS ts,
       substring(t.data::text from 1 for 90) AS data
FROM transaction_logs t WHERE t.call_id IN ('{ids}') ORDER BY t.call_id, t.created_at;"""
out = subprocess.run(['docker','exec','aplisay-postgres-1','psql','-U','llm','-d','llmvoice','-t','-A','-F','|','-c',sql],
                    capture_output=True, text=True, encoding='utf-8')
rows = [l.split('|') for l in out.stdout.strip().split('\n') if l.count('|') >= 3]

def parse(ts):
    return datetime.strptime(ts, '%Y-%m-%d %H:%M:%S.%f').replace(tzinfo=timezone.utc)

calls = {}
for row in rows:
    calls.setdefault(row[0], []).append((parse(row[2]), row[1], row[3] if len(row) > 3 else ''))

report = []
for r in sorted(res.values(), key=lambda r: r['speechEndEpochMs']):
    events = calls.get(r['callId'], [])
    speechEnd = datetime.fromtimestamp(r['speechEndEpochMs']/1000, tz=timezone.utc)
    rel = lambda t: round((t - speechEnd).total_seconds()*1000)
    user_final = next((t for t,ty,_ in events if ty=='user'), None)
    callouts = [(t, d) for t,ty,d in events if ty=='rest_callout']
    results = [t for t,ty,_ in events if ty=='function_results']
    tools = []
    for t, d in callouts:
        name = re.search(r'call/(\w+)', d)
        res_t = next((rt for rt in results if rt >= t), None)
        tools.append({'tool': name.group(1) if name else '?', 'start_ms': rel(t),
                      'dur_ms': round((res_t - t).total_seconds()*1000) if res_t else None})
    report.append({'label': r['label'], 'question': r['question'],
                   'stt_final_ms': rel(user_final) if user_final else None,
                   'first_tool_ms': rel(callouts[0][0]) if callouts else None,
                   'tools': tools, 'firstVoice_ms': r.get('firstVoiceLatencyMs'),
                   'reply_audio_ms': r.get('totalReplyAudioMs'), 'reply_end_ms': r.get('replyEndMs'),
                   'connectMs': r.get('connectMs')})

tag = sys.argv[1] if len(sys.argv) > 1 else 'analysis'
json.dump(report, open(f'{ROOT}/local-shims/e2e/latency/results/{tag}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

groups = {}
for r in report:
    groups.setdefault(r['label'].rsplit('-iter',1)[0], []).append(r)
for q, rs in groups.items():
    stt = [r['stt_final_ms'] for r in rs]; fv = [r['firstVoice_ms'] for r in rs]
    nt = [len(r['tools']) for r in rs]
    print(f"{q}: STT avg {mean(stt):.0f}ms {stt} | firstVoice avg {mean(fv):.0f}ms {fv} | tools/run {nt} | reply {[r['reply_audio_ms'] for r in rs]}")
    if any(r['tools'] for r in rs):
        te, mid, tail = [], [], []
        for r in rs:
            if r['tools']:
                last = max(t['start_ms'] + (t['dur_ms'] or 0) for t in r['tools'])
                te.append(last); mid.append(last - r['stt_final_ms']); tail.append(r['firstVoice_ms'] - last)
        print(f"   STTfinal→lastTool avg {mean(mid):.0f}ms {[round(x) for x in mid]} | lastTool→firstVoice avg {mean(tail):.0f}ms {[round(x) for x in tail]}")
        print(f"   tools: {[(t['tool'], t['dur_ms']) for r in rs for t in r['tools']]}")
