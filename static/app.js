const $ = id => document.getElementById(id);
const cells = Array.from({length:64}, (_,i) => {
  const c=document.createElement('div'); c.className='cell'; c.textContent='—';
  c.title=`Hàng ${Math.floor(i/8)+1}, cột ${i%8+1}: chưa có dữ liệu`;
  $('grid').append(c); return c;
});
let busy=false;
async function update(){
  try {
    const r=await fetch(liveCamera.paired?'/api/sync/pair'+($('preview').checked?'?depth=1':''):'/api/state',{signal:AbortSignal.timeout(4000)}); if(!r.ok){const e=await r.json();throw Error(e.error||'Không đọc được trạng thái');}
    const s=await r.json();if(liveCamera.paired){liveCamera.showPair(s);if(s.depth_jpeg)$('depth').src='data:image/jpeg;base64,'+s.depth_jpeg;}const tofLive=s.tof_age_s<1, rgbLive=liveCamera.isLive(s.rgb_age_s);
    if (s.deltar) $('depthNote').textContent=s.deltar.message;
    $('connection').textContent=tofLive&&rgbLive?'Đang nhận hai nguồn': 'Đang chờ kết nối thiết bị';
    $('tofRate').textContent=tofLive?`${s.tof_hz.toFixed(1)} Hz`:'Mất tín hiệu';
    $('fps').textContent=rgbLive?`${liveCamera.fps(s.fps).toFixed(1)} FPS`:'Mất tín hiệu';
    $('cameraEmpty').hidden=rgbLive; $('cameraEmpty').textContent=s.error||'Đang chờ camera…';
    $('rgb').style.opacity=rgbLive?'1':'0';
    $('cameraResolution').textContent=rgbLive&&liveCamera.width?`${liveCamera.width} × ${liveCamera.height}`:'—';
    $('cameraStatus').textContent=rgbLive?liveCamera.label:'Chưa nhận ảnh mới';
    const d=tofLive&&s.tof?s.tof.d:Array(64).fill(0);
    let valid=0;
    d.forEach((mm,i)=>{const c=cells[i];if(mm>0){valid++;c.textContent=mm;c.style.backgroundColor=`hsl(${155-Math.min(mm/4000,1)*115} 48% 78%)`;}else{c.textContent='—';c.style.backgroundColor='var(--invalid)';}c.title=`Hàng ${Math.floor(i/8)+1}, cột ${i%8+1}: ${mm>0?mm+' mm':'không hợp lệ'}`;});
    $('valid').textContent=tofLive?`${valid}/64 vùng hợp lệ`:'Chờ dữ liệu cảm biến';
    $('capture').disabled=!s.pair_ready||busy;
    $('pair').textContent=s.pair_ready?`Cặp theo clock mạch: lệch ${s.pair_skew_ms.toFixed(1)} ms · ngưỡng ${s.synchronization.threshold_ms} ms. Chưa hiệu chỉnh thời gian phơi sáng.`:(s.synchronization?.message||'Chờ cặp theo timestamp trên mạch.');
    if($('preview').checked){$('depth').style.opacity=tofLive?'1':'.2';$('depthMode').textContent=tofLive?(liveCamera.paired?'Nội suy ToF cùng cặp / Không phải DELTAR':'Nội suy ToF / Không phải DELTAR'):'ToF mất tín hiệu / Ảnh cũ';}
  } catch(e){if(liveCamera.paired){cells.forEach(c=>{c.textContent='—';c.style.backgroundColor='var(--invalid)';});$('tofRate').textContent='Chờ cặp';$('fps').textContent='Chờ cặp';$('pair').textContent=e.message;}$('connection').textContent=liveCamera.paired?'Chờ cặp RGB–ToF':'Mất kết nối máy chủ';$('capture').disabled=true;$('cameraEmpty').hidden=false;$('cameraEmpty').textContent=e.message;$('rgb').style.opacity='0';}
  setTimeout(update,liveCamera.paired?67:150);
}
$('preview').addEventListener('change',e=>{const on=e.target.checked;$('depth').hidden=!on;document.querySelector('.depth-placeholder').hidden=on;if(on&&!liveCamera.paired)$('depth').src='/stream/depth';else $('depth').removeAttribute('src');$('depthMode').textContent=on?'Nội suy ToF / Không phải DELTAR':'DELTAR / Chưa sẵn sàng';});
$('capture').addEventListener('click',async()=>{busy=true;$('capture').disabled=true;try{const r=await fetch('/api/capture',{method:'POST'});if(!r.ok){const e=await r.json();throw Error(e.error);}const url=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=url;a.download=`lumi-depth-${Date.now()}.zip`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);$('message').textContent='Đã lưu RGB và ToF kèm thời gian nhận. Cặp ghép theo timestamp trên mạch; chưa hiệu chuẩn không gian/phơi sáng.';}catch(e){$('message').textContent=e.message;}finally{busy=false;}});
update();

document.querySelector('.live-controls select').addEventListener('change',()=>{if($('preview').checked){if(liveCamera.paired)$('depth').removeAttribute('src');else $('depth').src='/stream/depth';}});

$('showDeltarRequirements').addEventListener('click',()=>{$('pipeline').open=true;});
if(location.hash==='#pipeline')$('pipeline').open=true;
