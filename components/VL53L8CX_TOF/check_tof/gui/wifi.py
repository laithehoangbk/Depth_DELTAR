"""Wi-Fi control serialized through the existing board console reader."""
import hashlib
import ipaddress
import json
import queue
import re
import threading
import time

WPA = 'wpa_cli -p/etc/wifi/wpa_supplicant/sockets -i wlan0 '
CONF = '/etc/wifi/wpa_supplicant/wpa_supplicant.conf'


class WifiControl:
    def __init__(self):
        self.jobs = queue.Queue(maxsize=2)
        self.lock = threading.Lock()
        self.state = {'state': 'waiting', 'message': 'Chờ kết nối USB', 'ssid': '', 'ip': '', 'networks': []}
        self.next_poll = 0
        self.scan_due = 0
        self.polled_at = 0.

    def snapshot(self):
        with self.lock:
            return dict(self.state, age_s=time.monotonic()-self.polled_at if self.polled_at else None)

    def update(self, **values):
        with self.lock:
            self.state.update(values)
            if 'wpa_state' in values:self.polled_at=time.monotonic()

    def submit(self, payload):
        action = payload.get('action')
        job = {'action': action}
        if action == 'connect':
            ssid, password = payload.get('ssid'), payload.get('password')
            if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or '\x00' in ssid:
                raise ValueError('Tên Wi-Fi phải dài 1–32 byte')
            if not isinstance(password, str) or not 8 <= len(password) <= 63 or any(ord(c) < 32 or ord(c) > 126 for c in password):
                raise ValueError('Mật khẩu WPA2 cần 8–63 ký tự ASCII')
            job['ssid_hex'] = ssid.encode().hex()
            job['psk'] = hashlib.pbkdf2_hmac('sha1', password.encode(), ssid.encode(), 4096, 32).hex()
        elif action not in ('scan', 'refresh', 'reconnect'):
            raise ValueError('Thao tác Wi-Fi không hợp lệ')
        try:
            self.jobs.put_nowait(job)
        except queue.Full:
            raise ValueError('Đang xử lý Wi-Fi, vui lòng chờ') from None
        self.update(message='Đã nhận yêu cầu, đang gửi xuống mạch…')

    def poll(self, exchange):
        text = exchange(WPA + 'status')
        fields = dict(re.findall(r'^([a-z_]+)=(.*)$', text, re.M))
        status = fields.get('wpa_state', 'DISCONNECTED')
        ip_text = exchange('ip -4 addr show wlan0')
        match = re.search(r'\binet (\d+\.\d+\.\d+\.\d+)/', ip_text)
        ip = match[1] if match else ''
        if ip:
            ipaddress.IPv4Address(ip)
        connected = status == 'COMPLETED' and bool(ip)
        self.update(state='connected' if connected else 'connecting' if status in ('ASSOCIATING', 'ASSOCIATED', '4WAY_HANDSHAKE', 'GROUP_HANDSHAKE', 'COMPLETED', 'SCANNING') else 'disconnected',
                    message='Đã kết nối Wi-Fi' if connected else 'Đang kết nối / chờ DHCP' if status != 'DISCONNECTED' else 'Chưa kết nối Wi-Fi — kiểm tra tên mạng, mật khẩu và băng tần 2,4 GHz',
                    ssid=fields.get('ssid', ''), ip=ip, wpa_state=status)

    def service(self, exchange):
        try:
            job = self.jobs.get_nowait()
        except queue.Empty:
            job = None
        scan_ready = bool(self.scan_due and time.monotonic() >= self.scan_due)
        if job is None and time.monotonic() < self.next_poll and not scan_ready:
            return False
        try:
            if job and job['action'] == 'connect':
                # Only hex SSID and a derived PSK cross the console; never log
                # command echoes or management responses in the ToF log.
                exchange('WF_SSID=' + job['ssid_hex'] + '; WF_PSK=' + job['psk'])
                exchange("umask 077; printf 'ctrl_interface=/etc/wifi/wpa_supplicant/sockets\\nupdate_config=1\\nnetwork={\\nssid=%s\\npsk=%s\\n}\\n' \"$WF_SSID\" \"$WF_PSK\" > " + CONF + '.new')
                exchange('test -s ' + CONF + '.new && mv ' + CONF + '.new ' + CONF + ' && sync')
                if not re.search(r'^OK$', exchange(WPA + 'reconfigure'), re.M):
                    raise RuntimeError('Không thể nạp cấu hình Wi-Fi trên mạch')
                exchange('unset WF_SSID WF_PSK')
                exchange('(/etc/wifi/udhcpc_wlan0 restart >/tmp/wifi-dhcp.log 2>&1 </dev/null &)')
                self.update(state='connecting', message='Đã lưu cấu hình; đang kết nối Wi-Fi…')
            if job and job['action'] == 'reconnect':
                exchange(WPA + 'reassociate')
                self.update(state='connecting', message='Đã yêu cầu kết nối lại mạng đã lưu')
            if job and job['action'] == 'scan':
                exchange(WPA + 'scan')
                self.scan_due = time.monotonic() + 3
                self.update(message='Đã yêu cầu quét; đang chờ kết quả mới')
            if scan_ready:
                results = exchange(WPA + 'scan_results')
                networks = []
                for line in results.splitlines():
                    fields = line.split('\t')
                    if len(fields) >= 5 and re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', fields[0]) and fields[4]:
                        networks.append({'ssid': fields[4], 'signal': int(fields[2]), 'frequency': int(fields[1])})
                self.scan_due = 0
                self.update(networks=networks)
            self.poll(exchange)
        except (OSError, RuntimeError, TimeoutError, ValueError):
            self.scan_due = 0
            self.update(state='error', message='Không lấy được trạng thái Wi-Fi qua USB; kiểm tra cổng và thử lại')
        finally:
            self.next_poll = time.monotonic() + 30
        return True


WIFI = WifiControl()
