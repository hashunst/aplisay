// One-off SIP REGISTER probe against the provider, to learn what it accepts.
// Mirrors what a softphone (MicroSIP) does. Usage:
//   node tools/sip-register-probe.mjs tcp
//   node tools/sip-register-probe.mjs udp
// Prints every response verbatim. Does NOT leave a registration behind
// (sends Expires:0 withdraw after a successful register, best effort).
import net from 'node:net';
import dgram from 'node:dgram';
import crypto from 'node:crypto';

const PROVIDER = '46.245.80.98';
const PORT = 5060;
const USER = '989008005112';
const PASS = '1qaz2qaz3qaz';
const LOCAL_IP = process.env.PROBE_LOCAL_IP || '192.168.1.34';

const transport = (process.argv[2] || 'tcp').toLowerCase();
const rand = () => crypto.randomBytes(8).toString('hex');
const callId = `${rand()}@aplisay-probe`;
const branch = z9 => `z9hG4bK${rand()}`;
const fromTag = rand();

function md5(s) { return crypto.createHash('md5').update(s).digest('hex'); }

function buildRegister({ branchId, auth }) {
  const viaExtra = transport === 'udp' ? ';rport' : ';rport';
  const lines = [
    `REGISTER sip:${PROVIDER}:${PORT} SIP/2.0`,
    `Via: SIP/2.0/${transport.toUpperCase()} ${LOCAL_IP}:5060;branch=${branchId}${viaExtra}`,
    `From: <sip:${USER}@${PROVIDER}>;tag=${fromTag}`,
    `To: <sip:${USER}@${PROVIDER}>`,
    `Call-ID: ${callId}`,
    `CSeq: ${auth ? 2 : 1} REGISTER`,
    `Contact: <sip:${USER}@${LOCAL_IP}:5060;transport=${transport}>`,
    `Expires: 120`,
    `Allow: INVITE, ACK, CANCEL, BYE, OPTIONS, INFO, REGISTER`,
    `Supported: timer`,
    `User-Agent: aplisay-probe/1.0`,
    `Max-Forwards: 70`,
  ];
  if (auth) {
    const { realm, nonce, algorithm } = auth;
    const algo = (algorithm || 'MD5').toUpperCase();
    const ha1 = md5(`${USER}:${realm}:${PASS}`);
    const ha2 = md5(`REGISTER:sip:${PROVIDER}:${PORT}`);
    const resp = algo === 'MD5' ? md5(`${ha1}:${nonce}:${ha2}`) : null;
    if (!resp) { console.log(`[probe] algorithm ${algorithm} not supported by probe`); process.exit(2); }
    lines.splice(7, 0, `Authorization: Digest username="${USER}", realm="${realm}", nonce="${nonce}", uri="sip:${PROVIDER}:${PORT}", response="${resp}", algorithm=${algo}`);
  }
  lines.push('Content-Length: 0', '');
  lines.push('');
  return lines.join('\r\n');
}

function parseHeaders(msg) {
  const head = msg.split('\r\n\r\n')[0];
  const headers = {};
  for (const line of head.split('\r\n').slice(1)) {
    const i = line.indexOf(':');
    if (i > 0) {
      const k = line.slice(0, i).trim().toLowerCase();
      headers[k] = line.slice(i + 1).trim();
    }
  }
  return { statusLine: head.split('\r\n')[0], headers };
}

function parseChallenge(headerValue) {
  const out = {};
  for (const part of headerValue.split(',')) {
    const m = part.match(/^\s*(\w+)="?([^";]*)"?/);
    if (m) out[m[1].toLowerCase()] = m[2];
  }
  return out;
}

async function probeTcp() {
  return new Promise((resolve) => {
    const sock = net.createConnection({ host: PROVIDER, port: PORT, timeout: 8000 });
    let buf = '';
    let step = 0;
    const send = (msg) => sock.write(msg);
    sock.on('data', (d) => {
      buf += d.toString();
      // SIP over TCP: one or more messages, each terminated by CRLF CRLF (no Content-Length needed for CL:0)
      while (buf.includes('\r\n\r\n')) {
        const idx = buf.indexOf('\r\n\r\n');
        const msg = buf.slice(0, idx + 4);
        buf = buf.slice(idx + 4);
        const { statusLine, headers } = parseHeaders(msg);
        console.log(`[tcp] <<< ${statusLine}`);
        for (const [k, v] of Object.entries(headers)) console.log(`[tcp]   ${k}: ${v}`);
        const code = parseInt(statusLine.split(' ')[1], 10);
        if (code === 401 || code === 407) {
          const chal = headers['www-authenticate'] || headers['proxy-authenticate'];
          if (!chal) { console.log('[tcp] challenge without header'); sock.end(); resolve(); return; }
          send(buildRegister({ branchId: branch(), auth: parseChallenge(chal) }));
        } else if (code === 200) {
          console.log('[tcp] === REGISTRATION SUCCEEDED ===');
          console.log('[tcp] granted expires:', headers['expires'] || '(see contact)');
          // withdraw
          setTimeout(() => {
            send(buildRegister({ branchId: branch(), auth: null }).replace('CSeq: 1 REGISTER', 'CSeq: 3 REGISTER').replace('Expires: 120', 'Expires: 0'));
            console.log('[tcp] sent withdraw (Expires: 0)');
            setTimeout(() => { sock.end(); resolve(); }, 1500);
          }, 500);
        } else {
          sock.end(); resolve();
        }
        if (step++ > 4) { sock.end(); resolve(); }
      }
    });
    sock.on('timeout', () => { console.log('[tcp] timeout'); sock.destroy(); resolve(); });
    sock.on('error', (e) => { console.log('[tcp] error:', e.message); resolve(); });
    sock.on('connect', () => {
      console.log('[tcp] connected to', `${PROVIDER}:${PORT}`);
      send(buildRegister({ branchId: branch(), auth: null }));
    });
  });
}

async function probeUdp() {
  return new Promise((resolve) => {
    const sock = dgram.createSocket('udp4');
    let step = 0;
    sock.on('message', (m, rinfo) => {
      const msg = m.toString();
      const { statusLine, headers } = parseHeaders(msg);
      console.log(`[udp] <<< ${statusLine} from ${rinfo.address}:${rinfo.port}`);
      for (const [k, v] of Object.entries(headers)) console.log(`[udp]   ${k}: ${v}`);
      const code = parseInt(statusLine.split(' ')[1], 10);
      if ((code === 401 || code === 407) && step++ < 3) {
        const chal = headers['www-authenticate'] || headers['proxy-authenticate'];
        if (chal) {
          const out = buildRegister({ branchId: branch(), auth: parseChallenge(chal) });
          sock.send(out, rinfo.port, rinfo.address);
        }
      } else if (code === 200) {
        console.log('[udp] === REGISTRATION SUCCEEDED (udp) ===');
        setTimeout(() => {
          const out = buildRegister({ branchId: branch(), auth: null }).replace('CSeq: 1 REGISTER', 'CSeq: 3 REGISTER').replace('Expires: 120', 'Expires: 0');
          sock.send(out, rinfo.port, rinfo.address);
          console.log('[udp] sent withdraw');
          setTimeout(() => { sock.close(); resolve(); }, 1500);
        }, 500);
      } else {
        setTimeout(() => { sock.close(); resolve(); }, 300);
      }
    });
    sock.on('error', (e) => { console.log('[udp] error:', e.message); resolve(); });
    sock.bind(0, '0.0.0.0', () => {
      console.log('[udp] bound ephemeral port, sending REGISTER to', `${PROVIDER}:${PORT}`);
      const out = buildRegister({ branchId: branch(), auth: null });
      sock.send(out, PORT, PROVIDER);
      setTimeout(() => { console.log('[udp] (no more responses; closing)'); sock.close(); resolve(); }, 6000);
    });
  });
}

if (transport === 'tcp') await probeTcp();
else if (transport === 'udp') await probeUdp();
else { console.log('usage: node sip-register-probe.mjs [tcp|udp]'); process.exit(1); }