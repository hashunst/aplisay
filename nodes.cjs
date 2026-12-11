const {ServerClient} = require('/usr/src/app/node_modules/livekit-server-sdk');
(async()=>{
  try{
    const c=new ServerClient('ws://127.0.0.1:7880',process.env.LIVEKIT_API_KEY,process.env.LIVEKIT_API_SECRET);
    const nodes=await c.listNodes();
    console.log('NODES:', JSON.stringify(nodes.map(n=>({id:n.id,type:n.type,ip:n.ip,version:n.version}))));
  }catch(e){console.log('ERR:',e.message)}
})();
