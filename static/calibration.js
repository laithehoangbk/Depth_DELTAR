(() => {
const section = document.getElementById('calibration');
const byId = id => document.getElementById(id);
let busy = false;
let statusData = null;
async function api(path, body) {
  const response = await fetch('/api/calibration/' + path, body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'Không thực hiện được yêu cầu.');
  return result;
}
function buttons() {
  const session = statusData?.session;
  byId('captureSample').disabled = busy || !session || !statusData?.current_image_size;
  byId('solve').disabled = busy || !session || session.samples.length < (session.config.kind === 'camera' ? 15 : 25);
  document.querySelector('#sessionForm button').disabled = busy;
  document.querySelectorAll('[data-activate]').forEach(button => button.disabled = busy);
}
async function refresh() {
  try {
    statusData = await api('status');
    const s = statusData;
    byId('size').textContent = s.current_image_size ? s.current_image_size.join(' × ') : 'Camera chưa có ảnh';
    byId('health').textContent = s.rig_compatible ? 'Đã áp dụng camera và mô hình tia ToF. Cần kiểm chứng vật đo độc lập.' :
      s.compatible ? 'Camera đã hiệu chuẩn. Chưa có ToF tương thích.' : 'Chưa có hiệu chuẩn camera tương thích.';
    byId('active').textContent = `Camera: ${s.active.camera || 'chưa có'}; ToF: ${s.active.rig || 'chưa có'}.`;
    byId('sessionInfo').textContent = s.session ? `${s.session.config.kind === 'camera' ? 'Camera' : 'ToF–camera'}: ${s.session.samples.length} mẫu, ${s.session.config.cols} × ${s.session.config.rows} góc trong, ô ${s.session.config.square_mm} mm.` : 'Chưa có phiên thu mẫu.';
    const list = byId('versions'); list.replaceChildren();
    if (!s.versions.length) list.textContent = 'Chưa có kết quả. Các phiên bản sẽ xuất hiện sau khi tính thành công.';
    for (const v of s.versions) {
      const row = document.createElement('article'); row.className = 'version';
      const title = document.createElement('h3');
      title.textContent = `${v.kind === 'camera' ? 'Camera' : 'ToF–camera'} / ${new Date(v.created_at * 1000).toLocaleString('vi-VN')}`;
      const detail = document.createElement('p');
      detail.textContent = v.kind === 'camera' ? `${v.sample_count} mẫu; RMS train ${v.train_rms_px.toFixed(3)} px; kiểm tra lớn nhất ${Math.max(...v.check_rms_px).toFixed(3)} px.` : `${v.sample_count} mẫu; RMS kiểm tra ${v.check_rms_mm.toFixed(1)} mm; ${v.valid_zones.filter(Boolean).length}/64 vùng.`;
      const note = document.createElement('p'); note.textContent = v.note;
      const apply = document.createElement('button'); apply.type = 'button'; apply.dataset.activate = v.id;
      apply.textContent = s.active[v.kind] === v.id ? 'Áp dụng lại bản này' : 'Áp dụng';
      apply.onclick = () => perform(() => api('activate', {id:v.id}), 'Đã áp dụng. Kiểm tra các điểm chiếu trên ảnh; kết quả chưa xác nhận histogram cho DELTAR.');
      const download = document.createElement('a'); download.href = '/api/calibration/export/' + v.id; download.textContent = 'Tải JSON';
      row.append(title, detail, note, apply, download); list.append(row);
    }
    buttons();
  } catch (error) { byId('health').textContent = error.message; }
}
async function perform(action, success) {
  if (busy) return;
  busy = true; buttons(); byId('actionStatus').textContent = 'Đang xử lý…';
  try { await action(); byId('actionStatus').textContent = success; }
  catch (error) { byId('actionStatus').textContent = error.message; }
  finally { busy = false; await refresh(); }
}
byId('sessionForm').onsubmit = event => {
  event.preventDefault();
  perform(() => api('start', {kind:byId('kind').value, cols:Number(byId('cols').value), rows:Number(byId('rows').value),
    square_mm:Number(byId('square').value), geometry_confirmed:byId('geometry').checked, radial_confirmed:byId('radial').checked}),
    'Đã tạo phiên mới. Thay đổi tư thế bảng giữa các lần thu mẫu.');
};
byId('captureSample').onclick = () => perform(() => api('capture', {full_plane:byId('fullPlane').checked}), 'Đã lưu ảnh và phép đo. Đổi tư thế bảng rồi thu tiếp.');
byId('solve').onclick = () => perform(() => api('solve', {}), 'Đã lưu phiên bản mới. Xem sai số và bấm Áp dụng nếu đạt yêu cầu.');
byId('previewImage').onload = () => { byId('previewImage').hidden = false; byId('previewError').hidden = true; setTimeout(preview, 1200); };
byId('previewImage').onerror = () => { byId('previewImage').hidden = true; byId('previewError').hidden = false; byId('previewError').textContent = 'Chưa nhận được ảnh camera mới.'; setTimeout(preview, 2000); };
function preview() {
  if (section.open) byId('previewImage').src = '/api/calibration/preview.jpg?t=' + Date.now();
}
section.addEventListener('toggle', () => { if (section.open) { preview(); refresh(); } });
function openFromHash() { if (location.hash === '#calibration') section.open = true; }
window.addEventListener('hashchange', openFromHash);
openFromHash();
setInterval(() => { if (section.open && !busy) refresh(); }, 5000);

})();
