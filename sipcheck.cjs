const {SipClient} = require('/usr/src/app/node_modules/livekit-server-sdk');
(async()=>{
  const key=process.env.LIVEKIT_API_KEY, sec=process.env.LIVEKIT_API_SECRET;
  try{
    const c=new SipClient('ws://127.0.0.1:7880',key,sec);
    const inb=await c.listSipInboundTrunk();
    const out=await c.listSipOutboundTrunk();
    const disp=await c.listSipDispatchRule();
    console.log('INBOUND TRUNKS:', JSON.stringify(inb));
    console.log('OUTBOUND TRUNKS:', JSON.stringify(out));
    console.log('DISPATCH RULES:', JSON.stringify(disp));
  }catch(e){console.log('ERR:', e.message)}
})();
