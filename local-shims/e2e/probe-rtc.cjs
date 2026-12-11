const rt = require('@livekit/rtc-node');
const fs = require('fs');
const url = 'ws://127.0.0.1:7880';
const token = fs.readFileSync('token.txt', 'utf8').trim();
const roomName = fs.readFileSync('room.txt', 'utf8').trim();
console.log('ROOM:', roomName);
const room = new rt.Room();
// dump available methods on Room instance
console.log('Room methods:', Object.getOwnPropertyNames(Object.getPrototypeOf(room)).filter(m => m !== 'constructor').join(', '));
const ev = [];
for (const k of Object.keys(rt.RoomEvent)) {
  try { room.on(rt.RoomEvent[k], (...a) => { ev.push(rt.RoomEvent[k]); console.log('EV:', rt.RoomEvent[k]); }); } catch(e) {}
}
room.connect(url, token).then(async () => {
  console.log('CONNECTED. localParticipant type:', room.localParticipant && room.localParticipant.constructor.name);
  if (room.localParticipant) console.log('LocalParticipant methods:', Object.getOwnPropertyNames(Object.getPrototypeOf(room.localParticipant)).filter(m=>m!=='constructor').join(', '));
  await new Promise(r => setTimeout(r, 8000));
  console.log('remoteParticipants count:', room.remoteParticipants.size);
  for (const [sid, p] of room.remoteParticipants) {
    console.log('  participant sid=', sid, 'identity=', p.identity, 'name=', p.name, 'ctor=', p.constructor.name);
    console.log('    P methods:', Object.getOwnPropertyNames(Object.getPrototypeOf(p)).filter(m=>m!=='constructor').join(', '));
    // look for track properties
    for (const key of ['audioTracks','videoTracks','tracks','trackPublications']) {
      if (p[key]) console.log('    ', key, Array.isArray(p[key]) ? p[key].length : (typeof p[key]));
    }
  }
  console.log('events seen:', ev.join(','));
  await room.disconnect();
  process.exit(0);
}).catch(e => { console.error('CONNECT ERROR:', e.message, e.stack); process.exit(1); });
