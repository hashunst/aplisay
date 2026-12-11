// Local inbound-INVITE probe: sends a minimal INVITE to the livekit-sip bridge
// to learn how trunk number matching behaves, without needing a real call.
// Usage: node tools/sip-ininvite-probe.mjs <called-number> [more-numbers...]
// Sends to the bridge's UDP 5060 (VM address). Prints the SIP response.
import dgram from 'node:dgram';
import crypto from 'node:crypto';

const BRIDGE = process.env.PROBE_BRIDGE || '192.168.65.6';
const BRIDGE_PORT = 5060;
const LOCAL = '192.168.1.34';
const rand = () => crypto.randomBytes(6).toString('hex');

const numbers = process.argv.slice(2);
if (!numbers.length) { console.log('usage: node sip-ininvite-probe.mjs <number> [...]'); process.exit(1); }

function buildInvite(num) {
  const tag = rand();
  const sdp = [
    'v=0',
    `o=- ${Date.now()} ${Date.now()} IN IP4 192.168.1.34`,
    's=probe',
    'c=IN IP4 192.168.1.34',
    't=0 0',
    'm=audio 40000 RTP/AVP 8 0',
    'a=rtpmap:8 PCMA/8000',
    'a=rtpmap:0 PCMU/8000',
    'a=sendrecv',
    '', ''
  ].join('\r\n');
  const lines = [
    `INVITE sip:${num}@94.183.53.57 SIP/2.0`,
    `Via: SIP/2.0/UDP ${LOCAL}:5060;branch=z9hG4bK${rand()};rport`,
    `From: <sip:09120000000@94.183.53.57>;tag=${tag}`,
    `To: <sip:${num}@94.183.53.57>`,
    `Call-ID: ${rand()}@ininvite-probe`,
    `CSeq: 1 INVITE`,
    `Contact: <sip:09120000000@${LOCAL}:5060;transport=udp>`,
    `Max-Forwards: 70`,
    `Content-Type: application/sdp`,
    `User-Agent: ininvite-probe/1.0`,
    `Content-Length: ${Buffer.byteLength(sdp)}`,
    '',
    sdp
  ];
  return lines.join('\r\n');
}

const num = numbers[0];
const sock = dgram.createSocket('udp4');
let done = false;
const finish = (msg) => { if (done) return; done = true; console.log(msg); sock.close(); process.exit(0); };
let lastStatus = '';
sock.on('message', (m) => {
  const head = m.toString().split('\r\n\r\n')[0];
  const status = head.split('\r\n')[0];
  lastStatus = status;
  console.log(`[probe ${num}] <<< ${status}`);
  for (const l of head.split('\r\n').slice(1)) {
    if (/^(warning|reason|p-hp|server|allow|contact)/i.test(l)) console.log('   ', l);
  }
});
sock.on('error', (e) => finish(`[probe ${num}] err ${e.message}`));
sock.bind(0, '0.0.0.0', () => {
  console.log(`[probe ${num}] sending INVITE sip:${num}@94.183.53.57 -> ${BRIDGE}:${BRIDGE_PORT}`);
  sock.send(buildInvite(num), BRIDGE_PORT, BRIDGE);
  setTimeout(() => finish(`[probe ${num}] final: ${lastStatus || 'no response'}`), 8000);
});