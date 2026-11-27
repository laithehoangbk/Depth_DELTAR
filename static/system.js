const $=id=>document.getElementById(id);
const text=(id,value)=>$(id).textContent=value;
const number=(v,d=1)=>typeof v==='number'&&Number.isFinite(v)?v.toFixed(d):'—';
const mb=kb=>typeof kb==='number'?`${number(kb/1024)} MB`:'—';
let latest=null,posting=false,renderedNetworks='',ssidEdited=false;
$('wifiSsid').addEventListener('input',()=>{ssidEdited=true;});
function uptime(s){if(typeof s!=='number')return '—';const days=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);return `${days?days+' ngày ':''}${h} giờ ${m} phút`;}
function chart(id,history,key,maxValue){
 const c=$(id),ctx=c.getContext('2d'),w=c.width,h=c.height;
 ctx.clearRect(0,0,w,h);const values=history.map(x=>x[key]).filter(x=>typeof x==='number'&&Number.isFinite(x));
 if(!values.length){ctx.fillStyle='#606c64';ctx.font='20px sans-serif';ctx.fillText('Chưa có mẫu',24,75);return;}
 const ceiling=maxValue||Math.max(20,...values)*1.1,pad=24;
 ctx.strokeStyle='#dce5df';ctx.beginPath();ctx.moveTo(pad,h-pad);ctx.lineTo(w-pad,h-pad);ctx.stroke();
 ctx.fillStyle='#606c64';ctx.font='16px sans-serif';ctx.fillText(number(ceiling,0),6,20);ctx.fillText('0',6,h-pad);
 ctx.strokeStyle='#008c4f';ctx.lineWidth=3;ctx.beginPath();let moving=true;
 history.forEach((row,i)=>{const v=row[key];if(typeof v!=='number'||!Number.isFinite(v)){moving=true;return;}const x=pad+i*(w-2*pad)/Math.max(1,history.length-1),y=h-pad-Math.min(v,ceiling)*(h-2*pad)/ceiling;if(moving)ctx.moveTo(x,y);else ctx.lineTo(x,y);moving=false;});ctx.stroke();
}
function pill(label,good){const el=document.createElement('span');el.className='health-pill '+(good?'good':'bad');el.textContent=label;return el;}
function render(s,stream){
 latest=s;const d=s.data||{},telemetry=d.board||{},b=telemetry.data||{},wifi=d.wifi||{},camera=d.camera||{},tof=d.tof||{},ping=d.ping||{},serial=d.serial||{};
 const age=telemetry.age_s==null?null:telemetry.age_s+(s.age_s||0),fresh=!!(s.fresh&&telemetry.fresh&&age<15);
 text('refreshState',s.fresh?'Đang theo dõi':'Chờ dịch vụ chẩn đoán');
 $('healthPills').replaceChildren(pill(`UART telemetry: ${fresh?'mới':'cũ / mất'}`,fresh),pill(`Ping: ${ping.state==='up'?'có phản hồi':ping.state==='down'?'mất phản hồi':'chưa rõ'}`,ping.state==='up'),pill(`RTSP: ${camera.ready?'sẵn sàng':'mất nguồn'}`,camera.ready),pill(`ToF: ${tof.state==='live'?'đang nhận':'chưa có frame mới'}`,tof.state==='live'));
 let diagnosis='Các đường dữ liệu đang hoạt động. Đối chiếu log bên dưới khi lỗi xuất hiện.';
 if(!s.fresh)diagnosis='Chưa có mẫu chẩn đoán mới từ dịch vụ trên PC.';
 else if(!fresh)diagnosis='Telemetry mạch đã quá hạn hoặc USB/UART không phản hồi. Các giá trị dưới đây là mẫu cũ, chưa thể kết luận mạch còn chạy.';
 else if(ping.state==='down')diagnosis='UART vẫn phản hồi nhưng ping PC → mạch thất bại. Đường mạng đang có vấn đề; xem RSSI và cảnh báo kernel.';
 else if(!camera.ready)diagnosis=ping.state==='up'?'Ping vẫn có phản hồi nhưng RTSP upstream chưa sẵn sàng. So sánh camera trên mạch và log mạng.':'RTSP chưa sẵn sàng; ping chưa đủ thông tin để xác định nguyên nhân.';
 else if(stream&&stream.rgb_age_s>=1)diagnosis='RTSP relay có nguồn, nhưng bộ giải mã trên PC chưa có ảnh mới.';
 text('diagnosis',diagnosis);
 text('sampleAge',`Telemetry UART: ${age==null?'chưa có mẫu':number(age)+' giây trước'} · ${telemetry.error||'cập nhật khoảng 5 giây'} · ping từ PC mỗi khoảng 3 giây.`);
 text('boardCpu',`${number(b.cpu_percent)}${b.cpu_percent!=null?' %':''}${!fresh&&b.cpu_percent!=null?' · cũ':''}`);
 text('loadAvg','Load 1 / 5 / 15 phút: '+(b.load_average||[]).map(x=>number(x,2)).join(' / '));
 const mem=b.memory||{};text('boardRam',mb(mem.available_kb));text('ramDetail',`Dùng ${mb(mem.used_kb)} / tổng ${mb(mem.total_kb)}${!fresh?' · mẫu cũ':''}`);
 $('ramMeter').style.width=mem.total_kb?Math.max(0,Math.min(100,100*mem.used_kb/mem.total_kb))+'%':'0%';
 const wireless=b.wireless||{};text('rssi',wireless.rssi_dbm==null?'—':`${number(wireless.rssi_dbm,0)} dBm`);
 text('radioDetail',`${number(wireless.frequency_mhz,0)} MHz · link ${number(wireless.link_speed_mbps,0)} Mb/s${!fresh?' · mẫu cũ':''}`);
 text('pingNow',ping.state==='up'?`${number(ping.rtt_ms)} ms`:ping.state==='down'?'Không phản hồi':'—');
 text('pingTarget',`Đích ${ping.target||'—'} · ${ping.message||'chờ ping'}`);
 text('pingLoss',ping.loss_percent==null?'—':`${number(ping.loss_percent)} %`);
 text('pingRange',`${ping.samples||0} mẫu ICMP · min/avg/max ${number(ping.min_ms)}/${number(ping.avg_ms)}/${number(ping.max_ms)} ms · jitter σ ${number(ping.jitter_ms)} ms`);
 text('uptime',uptime(b.uptime_s));text('tempDetail',`${number(b.temperature_c)} °C · CPU ${number(b.cpu_frequency_mhz,0)} MHz${!fresh?' · mẫu cũ':''}`);
 text('currentSsid',wifi.ssid||'—');text('wifiState',`${wifi.wpa_state||wifi.state||'—'} · ${wifi.message||''}`);
 text('ipGateway',`${b.ip||wifi.ip||camera.ip||'—'} / ${b.gateway||'—'}`);text('serialPort',serial.active_port||'Chưa mở cổng serial');
 if(!ssidEdited&&wifi.ssid&&document.activeElement!==$('wifiSsid'))$('wifiSsid').value=wifi.ssid;
 const canControl=!!serial.active_port;
 for(const id of ['wifiConnect','wifiReconnect','wifiScan','wifiRefresh'])$(id).disabled=posting||!canControl;
 const enc=fresh&&b.camera?b.camera:(camera.heartbeat_age_s!=null&&camera.heartbeat_age_s<15?camera.encoder:null);
 text('cameraEncoder',enc?`${enc.width}×${enc.height} · ${number(enc.fps)} FPS · ${number(enc.kbps,0)} kbit/s`:'Chưa có telemetry camera mới');
 text('cameraResources',enc?`CPU ${number(enc.cpu_percent)}% · RAM ${mb(enc.rss_kb)} · encode ${number(enc.detection?.encode_ms)} ms`:'—');
 text('relayState',`${camera.ready?'Sẵn sàng':'Không có nguồn'} · ${camera.rtsp_url||'chưa biết IP'} · beacon ${number(camera.heartbeat_age_s)} s`);
 text('decoderState',stream?`${number(stream.fps)} FPS · tuổi frame ${number(stream.rgb_age_s,2)} s${stream.error?' · '+stream.error:''}`:'Không lấy được trạng thái decoder');
 text('tofState',`${tof.state||'—'} · ${number(tof.delivery_hz)} Hz · tuổi frame ${number(tof.frame_age_s,2)} s · gaps thu/truyền ${tof.acquisition_gaps??'—'}/${tof.transport_gaps??'—'}`);
 const sync=stream?.synchronization||{};text('syncState',`Đạt ${sync.accepted??'—'} · loại ${sync.rejected??'—'} · P95 lệch ${number(sync.p95_skew_ms)} ms`);
 const gp=d.gateway_ping||{};text('gatewayPing',`${gp.target||'—'} · ${gp.state==='up'?number(gp.rtt_ms)+' ms':gp.message||'chưa có mẫu'}`);
 const net=b.network||{};text('traffic',`${number(net.rx_kbps)} / ${number(net.tx_kbps)} kbit/s${!fresh?' · mẫu cũ':''}`);
 text('netErrors',`RX ${net.rx_errors??'—'} / ${net.rx_dropped??'—'} · TX ${net.tx_errors??'—'} / ${net.tx_dropped??'—'} (error / drop)`);
 text('storage',b.storage?`${mb(b.storage.available_kb)} · đã dùng ${b.storage.used_percent}`:'—');
 const host=d.host||{};text('hostResources',`CPU ${number(host.cpu_percent)}% · RAM còn ${mb(host.memory_available_kb)} / ${mb(host.memory_total_kb)}`);
 const networkKey=JSON.stringify(wifi.networks||[]);
 if(networkKey!==renderedNetworks){renderedNetworks=networkKey;$('networks').replaceChildren();for(const n of wifi.networks||[]){const button=document.createElement('button');button.type='button';const name=document.createElement('span'),signal=document.createElement('span');name.textContent=n.ssid;signal.textContent=`${n.signal} dBm · ${n.frequency} MHz`;button.append(name,signal);button.onclick=()=>{$('wifiSsid').value=n.ssid;ssidEdited=true;$('wifiPassword').focus();};$('networks').append(button);}}
 chart('cpuChart',s.history||[],'cpu',100);chart('ramChart',s.history||[],'ram_used_percent',100);chart('pingChart',s.history||[],'ping_ms');
 const events=[...(s.events||[]),...(telemetry.events||[])].sort((a,b)=>b.at-a.at).slice(0,80);
 $('eventList').replaceChildren();if(!events.length)$('eventList').textContent='Chưa có sự kiện.';
 for(const event of events){const row=document.createElement('div'),when=document.createElement('time'),message=document.createElement('span');row.className='event-row';when.textContent=new Date(event.at*1000).toLocaleString('vi-VN');message.textContent=event.message;row.append(when,message);$('eventList').append(row);}
}
async function command(payload){
 posting=true;for(const id of ['wifiConnect','wifiReconnect','wifiScan','wifiRefresh'])$(id).disabled=true;
 text('wifiMessage','Đang gửi yêu cầu qua UART…');$('wifiMessage').className='action-message';
 try{const r=await fetch('/api/system/wifi',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:AbortSignal.timeout(6000)});const s=await r.json();if(!r.ok)throw Error(s.error||'Không gửi được cấu hình.');text('wifiMessage',payload.action==='connect'?'Đã nhận yêu cầu lưu mạng. Chờ trạng thái IP và ping cập nhật.':'Đã nhận yêu cầu. Chờ trạng thái mạch cập nhật.');}
 catch(e){text('wifiMessage',e.message);$('wifiMessage').className='action-message error';}
 finally{posting=false;$('wifiPassword').value='';}
}
$('wifiForm').addEventListener('submit',e=>{e.preventDefault();if($('wifiForm').reportValidity())command({action:'connect',ssid:$('wifiSsid').value,password:$('wifiPassword').value});});
$('wifiReconnect').addEventListener('click',()=>command({action:'reconnect'}));
$('wifiScan').addEventListener('click',()=>command({action:'scan'}));
$('wifiRefresh').addEventListener('click',()=>command({action:'refresh'}));
$('downloadDiagnostics').addEventListener('click',()=>{if(!latest)return;const blob=new Blob([JSON.stringify(latest,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`v851s-diagnostics-${Date.now()}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
async function poll(){
 try{const [mr,sr]=await Promise.all([fetch('/api/system',{signal:AbortSignal.timeout(5000)}),fetch('/api/state',{signal:AbortSignal.timeout(5000)})]);if(!mr.ok)throw Error('Không lấy được chẩn đoán.');render(await mr.json(),sr.ok?await sr.json():null);}
 catch(e){text('refreshState','Mất kết nối web');text('diagnosis',e.message);$('healthPills').replaceChildren(pill('Không đọc được trạng thái mới',false));}
 setTimeout(poll,3000);
}
poll();
