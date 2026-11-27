"""Read-only board diagnostics, serialized by the existing UART worker."""
from collections import deque
import re
import threading
import time

# Fixed commands only: no values from HTTP are interpolated into shell code.
COMMAND = r"""printf '\n__MON_BOOT__\n'; cat /proc/sys/kernel/random/boot_id; printf '\n__MON_UPTIME__\n'; cat /proc/uptime; printf '\n__MON_CPU__\n'; read mon_cpu < /proc/stat; printf '%s\n' "$mon_cpu"; printf '\n__MON_MEM__\n'; cat /proc/meminfo; printf '\n__MON_LOAD__\n'; cat /proc/loadavg; printf '\n__MON_NET__\n'; cat /proc/net/dev; printf '\n__MON_WIRELESS__\n'; cat /proc/net/wireless; printf '\n__MON_SIGNAL__\n'; wpa_cli -p/etc/wifi/wpa_supplicant/sockets -i wlan0 signal_poll; printf '\n__MON_IP__\n'; ip -4 addr show wlan0; printf '\n__MON_ROUTE__\n'; ip route; printf '\n__MON_TEMP__\n'; cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null; printf '\n__MON_FREQ__\n'; cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null; printf '\n__MON_SPACE__\n'; df -k /mnt/UDISK; printf '\n__MON_CAMERA__\n'; grep -oE '"(width|height|fps|kbps|cpu_percent|rss_kb|encode_ms|uptime_s)"[ ]*:[ ]*[^,}]+' /run/camera-rtsp.json 2>/dev/null; printf '\n__MON_END__\n'; true"""

# Keep each console line below the board shell's line-edit buffer.
COMMANDS=[]
chunk=[]
for command in COMMAND.split('; '):
    if len('; '.join(chunk+[command])) > 360:
        COMMANDS.append('; '.join(chunk)+'; true'); chunk=[]
    chunk.append(command)
if chunk:COMMANDS.append('; '.join(chunk)+'; true')


def sections(text):
    parts = re.split(r'^__MON_([A-Z]+)__\s*$', text.replace('\r',''), flags=re.M)
    return {parts[i]: parts[i+1].strip() for i in range(1,len(parts)-1,2)}


def parse(text):
    s = sections(text)
    boot = re.findall(r'^[a-f0-9-]{36}$',s.get('BOOT',''),re.M)
    if not boot:
        raise ValueError('Missing board boot identity')
    uptime=re.search(r'^(\d+(?:\.\d+)?) +\d+(?:\.\d+)?$',s['UPTIME'],re.M)
    if not uptime:raise ValueError('Missing uptime')
    result = dict(boot_id=boot[0], uptime_s=float(uptime[1]))
    cpu_match=re.search(r'^cpu +[0-9 ]+$',s['CPU'],re.M)
    cpu=cpu_match[0].split() if cpu_match else []
    if len(cpu)<5 or cpu[0]!='cpu':
        raise ValueError('Missing CPU counters')
    values = list(map(int,cpu[1:9]))  # exclude guest/guest_nice (already counted in user)
    result['_cpu']=(sum(values),values[3]+(values[4] if len(values)>4 else 0))
    mem = {k:int(v) for k,v in re.findall(r'^(\w+):\s+(\d+)',s.get('MEM',''),re.M)}
    available = mem.get('MemAvailable')
    result['memory'] = dict(total_kb=mem.get('MemTotal'),available_kb=available,
                           used_kb=mem['MemTotal']-available if available is not None and 'MemTotal' in mem else None,
                           buffers_kb=mem.get('Buffers'),cached_kb=mem.get('Cached'))
    result['load_average'] = [float(x) for x in s.get('LOAD','').split()[:3]]
    fields = dict(re.findall(r'^([A-Z_]+)=(-?\d+)',s.get('SIGNAL',''),re.M))
    result['wireless'] = {key:int(fields[name]) if name in fields else None for key,name in
                          [('rssi_dbm','RSSI'),('link_speed_mbps','LINKSPEED'),('frequency_mhz','FREQUENCY'),('noise_dbm','NOISE')]}
    if result['wireless']['noise_dbm'] is not None and not -127<=result['wireless']['noise_dbm']<=0:
        result['wireless']['noise_dbm']=None
    net = re.search(r'^\s*wlan0:\s*(.*)$',s.get('NET',''),re.M)
    if net:
        v=list(map(int,net[1].split()))
        if len(v)>=16:
            result['network'] = dict(rx_bytes=v[0],rx_errors=v[2],rx_dropped=v[3],tx_bytes=v[8],tx_errors=v[10],tx_dropped=v[11])
    for key,name,scale in [('temperature_c','TEMP',1000),('cpu_frequency_mhz','FREQ',1000)]:
        v=re.search(r'^(-?\d+)$',s.get(name,''),re.M)
        result[key] = int(v[1])/scale if v else None
    address=re.search(r'\binet (\d+\.\d+\.\d+\.\d+)/',s.get('IP',''))
    result['ip']=address[1] if address else None
    wireless=re.search(r'^\s*wlan0:\s*(.*)$',s.get('WIRELESS',''),re.M)
    if result['wireless']['rssi_dbm'] is None and wireless:
        fields=wireless[1].split()
        if len(fields)>2:
            try:
                level=float(fields[2])
                if -127<=level<0:result['wireless']['rssi_dbm']=level
            except ValueError:pass
    gateway=re.search(r'^default via (\d+\.\d+\.\d+\.\d+)',s.get('ROUTE',''),re.M)
    result['gateway'] = gateway[1] if gateway else None
    space=s.get('SPACE','').splitlines()
    result['storage'] = None
    for line in space[1:]:
        f=line.split()
        if len(f)>=6 and all(x.isdigit() for x in f[1:4]):
            result['storage']=dict(total_kb=int(f[1]),used_kb=int(f[2]),available_kb=int(f[3]),used_percent=f[4]);break
    camera_fields=re.findall(r'^"([a-z_]+)" *: *(-?\d+(?:\.\d+)?)',s.get('CAMERA',''),re.M)
    cam={k:float(v) if '.' in v else int(v) for k,v in camera_fields}
    if cam:
        cam['detection']=dict(encode_ms=cam.pop('encode_ms',None))
    result['camera']=cam or None
    kernel_lines=[x[7:] if x.startswith('MONLOG:') else x for x in s.get('ERRORS','').splitlines()]
    result['kernel_events'] = [x[:500] for x in kernel_lines if re.match(r'^\[\s*\d',x)][-12:]
    return result


class BoardTelemetry:
    def __init__(self):
        self.lock=threading.Lock();self.next_poll=0.;self.updated_at=0.
        self.data=None;self.previous=None;self.error='Chờ mẫu qua USB/UART'
        self.events=deque(maxlen=80);self.seen=deque(maxlen=160)

    def record_kernel(self,line):
        if not re.match(r'^\[\s*\d',line) or not re.search(r'TXRX|BH_WRN|timeout|ERROR|panic|Oops|watchdog|HT40',line):
            return
        with self.lock:
            identity=((self.data or {}).get('boot_id'),line)
            if identity not in self.seen:
                self.seen.append(identity)
                self.events.append(dict(at=time.time(),message=line[:500],kind='kernel'))

    def snapshot(self):
        with self.lock:
            age=time.monotonic()-self.updated_at if self.updated_at else None
            return dict(data=self.data,age_s=age,fresh=age is not None and age<15,error=self.error,events=list(self.events))

    def service(self,exchange):
        if time.monotonic()<self.next_poll:return False
        self.next_poll=time.monotonic()+5
        try:
            try:
                exchange('stty -echo 2>/dev/null || busybox stty -echo 2>/dev/null || true')
                data=parse('\n'.join(exchange(command) for command in COMMANDS))
            finally:
                exchange('stty echo 2>/dev/null || busybox stty echo 2>/dev/null || true')
            now=time.monotonic()
            total,idle=data.pop('_cpu');data['cpu_percent']=None
            with self.lock:
                previous=self.previous
                if previous and previous[0]==data['boot_id']:
                    dt=total-previous[1];di=idle-previous[2]
                    if dt>0 and 0<=di<=dt:data['cpu_percent']=round(100*(dt-di)/dt,1)
                    seconds=data['uptime_s']-previous[3]
                    net=data.get('network');old=previous[4]
                    if seconds>0 and net and old:
                        for direction in ('rx','tx'):
                            delta=net[direction+'_bytes']-old[direction+'_bytes']
                            net[direction+'_kbps']=round(delta*8/seconds/1000,1) if delta>=0 else None
                elif previous:
                    self.events.append(dict(at=time.time(),message='Mạch đã reboot; boot ID thay đổi',kind='boot'))
                self.previous=(data['boot_id'],total,idle,data['uptime_s'],dict(data.get('network') or {}))
                for line in data['kernel_events']:
                    identity=(data['boot_id'],line)
                    if identity not in self.seen:
                        self.seen.append(identity);self.events.append(dict(at=time.time(),message=line,kind='kernel'))
                data['kernel_events']=[e['message'] for e in self.events if e.get('kind')=='kernel'][-12:]
                self.data=data;self.updated_at=now;self.error=''
        except (OSError,RuntimeError,TimeoutError,ValueError,KeyError,IndexError) as exc:
            with self.lock:self.error='Không lấy được telemetry qua UART: '+type(exc).__name__
        return True


TELEMETRY=BoardTelemetry()
