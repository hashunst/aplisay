const rt = require('@livekit/rtc-node');
const fs = require('fs');
const url = 'ws://127.0.0.1:7880';
const token = fs.readFileSync('token.txt','utf8').trim();
const room = new rt.Room();
for (const k of ['TrackSubscribed','TrackPublished','ParticipantConnected']) {
  room.on(rt.RoomEvent[k], (...a) => {
    console.log('=== ' + k + ' args(' + a.length + '):');
    a.forEach((x, i) => {
      console.log('  ['+i+'] type=' + (x && x.constructor.name) + ' keys=' + (x ? Object.keys(x).slice(0,12).join(',') : 'none'));
      if (x && x.track) console.log('      .track type=' + x.track.constructor.name + ' kind=' + x.track.kind + ' isAudio=' + x.track.isAudio + ' name=' + x.track.name + ' sr=' + (x.track.audioFrame && x.track.audioFrame.sampleRate));
    });
  });
}
room.connect(url, token).then(async () => {
  console.log('CONNECTED, waiting for agent...');
  await new Promise(r => setTimeout(r, 6000));
  await room.disconnect();
  process.exit(0);
}).catch(e => { console.error('ERR', e.message); process.exit(1); });
