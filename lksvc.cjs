const {RoomServiceClient} = require('/usr/src/app/node_modules/livekit-server-sdk');
(async()=>{
  const c=new RoomServiceClient('ws://127.0.0.1:7880',process.env.LIVEKIT_API_KEY,process.env.LIVEKIT_API_SECRET);
  try{ const rooms=await c.listRooms(); console.log('ROOMS:', rooms.map(r=>r.name).join(', ')||'(none)'); }
  catch(e){ console.log('ROOM ERR:', e.message); }
})();
