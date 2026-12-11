// One-off: clear the digest-auth fields from the live inbound trunk.
// The provider (OpenSIPS, registration model) does not send Proxy-Authorization
// on INVITEs, so trunk-level auth would 407 every inbound call. Auth happens
// at REGISTER time now, not per-INVITE.
const {SipClient} = require('/usr/src/app/node_modules/livekit-server-sdk');
(async()=>{
  const {RoomServiceClient} = require('/usr/src/app/node_modules/livekit-server-sdk');
  const c=new SipClient('ws://127.0.0.1:7880',process.env.LIVEKIT_API_KEY,process.env.LIVEKIT_API_SECRET);
  const trunks=await c.listSipInboundTrunk();
  const t=trunks.find(x=>x.name==='Aplisay');
  if(!t){console.log('ERR: inbound trunk Aplisay not found');process.exit(1);}
  console.log('BEFORE: authUsername=%j authPassword set=%s numbers=%j', t.authUsername||'', !!(t.authPassword), t.numbers);
  // LiveKit refuses an update that clears every security field, so numbers
  // must be sent alongside the empty auth. Candidate DID formats added.
  const numbers=[...new Set([...(t.numbers||[]), '02191692324', '+982191692324', '112', '989008005112'])];
  const upd=await c.updateSipInboundTrunk(t.sipTrunkId,{numbers, authUsername:'',authPassword:''});
  console.log('UPDATED:', JSON.stringify({authUsername:upd.authUsername, authPasswordSet:!!upd.authPassword, numbers:upd.numbers}));
  const after=await c.listSipInboundTrunk();
  const t2=after.find(x=>x.name==='Aplisay');
  console.log('AFTER: authUsername=%j authPassword set=%s', t2.authUsername||'', !!(t2.authPassword));
})().catch(e=>{console.log('ERR:', e.message);process.exit(1)});