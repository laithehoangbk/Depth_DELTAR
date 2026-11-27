// Reuse the existing MediaMTX reader. ToF and dataset capture remain independent.
(() => {
  const image=document.querySelector('[data-live-camera]');
  const video=document.createElement('video');
  video.autoplay=true;video.muted=true;video.playsInline=true;video.hidden=true;
  image.before(video);
  const controls=document.createElement('div');controls.className='live-controls';
  const select=document.createElement('select');select.setAttribute('aria-label','Cách xem camera');
  for(const [value,text] of [['webrtc','WebRTC · độ trễ thấp'],['mjpeg','MJPEG · tương thích']]){
    const option=document.createElement('option');option.value=value;option.textContent=text;select.append(option);
  }
  if(image.id==='rgb'){
    const option=document.createElement('option');option.value='paired';option.textContent='RGB–ToF · cặp đồng bộ';select.append(option);
  }
  const status=document.createElement('span');status.setAttribute('role','status');
  controls.append(select,status);image.closest('.panel').append(controls);
  let reader=null,receiver=null,lastFrame=0,connectedAt=0,count=0,windowAt=0,rate=0;
  let lastStats=null,statsBusy=false;
  const metrics=window.liveCamera={
    get width(){return select.value==='webrtc'?video.videoWidth:image.naturalWidth;},
    get paired(){return select.value==='paired';},
    showPair(s){image.src='data:image/jpeg;base64,'+s.rgb_jpeg;lastFrame=performance.now();status.textContent=`Cặp timestamp · lệch ${s.sync.skew_ms.toFixed(1)} ms`;},
    get height(){return select.value==='webrtc'?video.videoHeight:image.naturalHeight;},
    get label(){return select.value==='paired'?'RGB–ToF / Timestamp trên mạch':select.value==='webrtc'?'H.264 / WebRTC trực tiếp':'MJPEG / Giải mã trên PC';},
    isLive(age){return select.value==='webrtc'?lastFrame>0&&performance.now()-lastFrame<1500:Number.isFinite(age)&&age<1;},
    fps(fallback){return select.value==='webrtc'?rate:Number(fallback)||0;},
    stats:null
  };
  function connect(){
    if(reader)reader.close();reader=null;receiver=null;video.srcObject=null;
    lastFrame=0;count=0;rate=0;windowAt=performance.now();lastStats=null;metrics.stats=null;
    image.removeAttribute('src');image.hidden=select.value==='webrtc';video.hidden=!image.hidden;
    if(select.value==='paired'){status.textContent='Đang ghép RGB–ToF theo timestamp…';return;}
    if(select.value==='mjpeg'){image.src='/stream/rgb';status.textContent='Ảnh JPEG từ PC';return;}
    connectedAt=performance.now();status.textContent='Đang kết nối WebRTC…';
    reader=new MediaMTXWebRTCReader({url:`http://${location.hostname}:8889/camera/whep`,
      onError:()=>{status.textContent='Đang kết nối lại WebRTC…';},
      onTrack:event=>{
        if(event.track.kind!=='video')return;
        receiver=event.receiver;
        try{if('jitterBufferTarget' in receiver)receiver.jitterBufferTarget=0;}catch(_){}
        video.srcObject=event.streams[0];video.play().catch(()=>{});
      }
    });
  }
  function frame(now){
    lastFrame=now;count++;
    if(now-windowAt>=1000){rate=count*1000/(now-windowAt);count=0;windowAt=now;}
    video.requestVideoFrameCallback(frame);
  }
  if(video.requestVideoFrameCallback)video.requestVideoFrameCallback(frame);
  else video.addEventListener('timeupdate',()=>{lastFrame=performance.now();});
  select.addEventListener('change',()=>{localStorage.setItem('camera-view-transport',select.value);connect();});
  const saved=localStorage.getItem('camera-view-transport');select.value=saved==='mjpeg'||(saved==='paired'&&image.id==='rgb')?saved:'webrtc';
  setInterval(async()=>{
    if(select.value!=='webrtc')return;
    const now=performance.now();
    if(!lastFrame&&now-connectedAt>20000){
      select.value='mjpeg';connect();status.textContent='WebRTC chưa phát được; đang dùng MJPEG. Có thể chọn lại WebRTC.';return;
    }
    if(lastFrame&&now-lastFrame>10000){connect();return;}
    if(!receiver||statsBusy)return;
    statsBusy=true;
    try{
      const report=await receiver.getStats();
      report.forEach(r=>{
        if(r.type!=='inbound-rtp'||r.kind!=='video')return;
        if(lastStats){
          const frames=r.jitterBufferEmittedCount-lastStats.jitterBufferEmittedCount;
          const decoded=r.framesDecoded-lastStats.framesDecoded;
          const buffer=frames>0?1000*(r.jitterBufferDelay-lastStats.jitterBufferDelay)/frames:0;
          const decode=decoded>0?1000*(r.totalDecodeTime-lastStats.totalDecodeTime)/decoded:0;
          metrics.stats={buffer_ms:buffer,decode_ms:decode,frames_decoded:r.framesDecoded,frames_dropped:r.framesDropped};
          status.textContent=`WebRTC · đệm ${buffer.toFixed(0)} ms · giải mã ${decode.toFixed(1)} ms`;
          status.title='Thời gian đệm và giải mã trong trình duyệt; không phải độ trễ từ sensor đến màn hình.';
        }
        lastStats=r;
      });
    }catch(_){}finally{statsBusy=false;}
  },2000);
  window.addEventListener('pagehide',()=>{if(reader)reader.close();});
  connect();
})();
