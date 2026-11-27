const $ = id => document.getElementById(id);
const numeric = ['fps','bitrate_kbps','gop','qp_min','qp_max','qp_init','vbr_quality'];
let latest=null, dirty=false, applying=false, polling=false, loaded=false;
const presets={economy:{bitrate_kbps:400,gop:15,qp_min:20,qp_max:42,qp_init:30,rc_mode:'vbr',vbr_quality:10},balanced:{bitrate_kbps:1000,gop:15,qp_min:18,qp_max:36,qp_init:28,rc_mode:'vbr',vbr_quality:15},detail:{bitrate_kbps:1600,gop:15,qp_min:18,qp_max:32,qp_init:26,rc_mode:'vbr',vbr_quality:18}};
function message(text,kind=''){ $('settingsStatus').textContent=text; $('settingsStatus').className='settings-status '+kind; }
function fill(s){
  numeric.forEach(k=>$(k).value=s[k]); $('profile').value=s.profile; $('rc_mode').value=s.rc_mode;
  $('resolution').value=`${s.width}x${s.height}`; $('preset').value=Object.keys(presets).find(k=>Object.entries(presets[k]).every(([key,value])=>s[key]===value))||'custom'; hints();
}
function hints(){
  const rc=$('rc_mode').value, fps=Number($('fps').value),gop=Number($('gop').value);
  $('vbrField').hidden=rc!=='vbr'; $('bitrate_kbps').readOnly=rc==='fixqp';
  $('rateHint').textContent=rc==='fixqp'?'QP cố định dùng giá trị QP khởi tạo/cố định. Bitrate có thể tăng theo độ phức tạp cảnh, không bị giới hạn bởi ô bitrate.':rc==='vbr'?'VBR ưu tiên chất lượng theo nội dung ảnh; bitrate tối đa và mức chất lượng được áp dụng cùng giới hạn QP.':'CBR hướng tới bitrate mục tiêu. Lưu lượng thực vẫn có thể thấp hơn trong cảnh ít chuyển động.';
  $('gopHint').textContent=fps&&gop?`Khoảng ${(gop/fps).toFixed(2)} giây giữa các I-frame.`:'—';
}
function settings(){ const [width,height]=$('resolution').value.split('x').map(Number);const s={width,height,profile:$('profile').value,rc_mode:$('rc_mode').value};numeric.forEach(k=>s[k]=Number($(k).value));return s; }
$('settingsFields').addEventListener('input',()=>{dirty=true;hints();});
$('settingsFields').addEventListener('change',()=>{dirty=true;hints();});
$('preset').addEventListener('change',()=>{const p=presets[$('preset').value];if(!p)return;Object.entries(p).forEach(([k,v])=>$(k).value=v);dirty=true;hints();message('Preset đã điền vào biểu mẫu. Bấm Lưu & áp dụng để gửi xuống mạch.');});
$('reloadSettings').addEventListener('click',()=>{if(latest?.active){fill(latest.active.settings);dirty=false;message('Đã điền cấu hình đang chạy trên mạch.');}});
$('defaultSettings').addEventListener('click',()=>{if(latest){fill(latest.defaults);dirty=true;message('Đã điền mặc định. Chưa thay đổi camera cho đến khi áp dụng.');}});
$('settingsForm').addEventListener('submit',async e=>{
 e.preventDefault();if(!$('settingsForm').reportValidity())return;
 const s=settings();if(!(s.qp_min<=s.qp_init&&s.qp_init<=s.qp_max)){message('QP phải thỏa mãn: thấp nhất ≤ khởi tạo/cố định ≤ cao nhất.','error');return;}
 applying=true;$('applySettings').disabled=true;message('Đang gửi cấu hình…');
 try{const r=await fetch('/api/camera/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({settings:s}),signal:AbortSignal.timeout(6000)});const data=await r.json();if(!r.ok)throw Error(data.error||'Không gửi được cấu hình.');dirty=false;message('Đã nhận yêu cầu. Chờ mạch phát video với cấu hình mới…');}
 catch(e){applying=false;message(e.message,'error');}
});
async function poll(){
 if(polling)return;polling=true;
 try{
  const [cr,sr]=await Promise.all([fetch('/api/camera/config',{signal:AbortSignal.timeout(5000)}),fetch('/api/state',{signal:AbortSignal.timeout(5000)})]);
  const config=await cr.json();if(!cr.ok)throw Error(config.error||'Không đọc được cấu hình camera.');latest=config;
  const state=await sr.json(), active=config.active, fresh=active?.fresh&&active.frames>0;
  const pending=['queued','applying','waiting'].includes(config.control.state);applying=pending;
  $('settingsFields').disabled=!fresh||pending;$('applySettings').disabled=!fresh||pending;
  $('resolution').disabled=active?.mode!=='stream';
  $('resolutionHint').textContent=active?.mode==='stream'?'HD chỉ áp dụng ở chế độ không chạy AI.':'Model AI hiện giữ độ phân giải camera; các tham số encoder khác vẫn chỉnh được.';
  if(active&&(!loaded||(!dirty&&config.control.state==='applied'))){fill(active.settings);loaded=true;}
  $('connectionBadge').textContent=fresh?'Đang nhận camera':'Chờ camera';
  $('cameraMode').textContent=active?.mode==='stream'?'AI đã tắt':active?.mode?'AI: '+active.mode:'—';
  const img=$('cameraPreview'), live=liveCamera.isLive(state.rgb_age_s);
  $('previewEmpty').hidden=live;img.style.opacity=live?'1':'0';
  $('previewFormat').textContent=live&&liveCamera.width?`${liveCamera.width} × ${liveCamera.height}`:'—';
  $('previewStage').style.aspectRatio=live&&liveCamera.width?`${liveCamera.width}/${liveCamera.height}`:'4/3';
  $('previewFps').textContent=live?`${liveCamera.fps(state.fps).toFixed(1)} FPS hiển thị`:'Chờ ảnh';
  $('sourceHealth').textContent=state.tof_age_s<1?`ToF đang nhận ${Number(state.tof_hz).toFixed(1)} Hz`:'ToF chưa có dữ liệu mới';
  if(active){const s=active.settings;$('activeSummary').textContent=`Đang chạy: H.264 ${s.profile} · ${s.width}×${s.height} · mục tiêu ${s.fps} FPS · ${Number(active.kbps||0).toFixed(0)} kbit/s thực tế.`;}
  if(pending||config.control.state==='error'||(config.control.state==='applied'&&!dirty))message(config.control.message,config.control.state==='error'?'error':config.control.state==='applied'?'success':'');
  else if(!loaded)message('Chưa nhận được cấu hình encoder từ mạch.');
  else if(!dirty)message('Đang hiển thị cấu hình thực tế của mạch.');
 }
 catch(e){$('connectionBadge').textContent='Mất kết nối';$('settingsFields').disabled=true;$('applySettings').disabled=true;message(e.message,'error');}
 finally{polling=false;setTimeout(poll,1500);}
}
poll();
