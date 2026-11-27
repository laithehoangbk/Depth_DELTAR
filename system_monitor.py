"""Cached diagnostics. ICMP runs on PC; only the existing bridge owns UART."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import threading
import time
import urllib.request

BRIDGE = os.environ.get('BOARD_BRIDGE_URL','http://127.0.0.1:8515').rstrip('/')


def fetch(path):
    with urllib.request.urlopen(BRIDGE+path,timeout=3) as r:
        return json.load(r)


def ping(ip):
    try:
        ip=str(ipaddress.IPv4Address(ip))
    except (ValueError,TypeError):
        return dict(state='unavailable',target=None,rtt_ms=None,message='Chưa biết IP mạch')
    try:
        r=subprocess.run(['ping','-n','-c','1','-W','1',ip],capture_output=True,text=True,timeout=2)
        match=re.search(r'time[=<]([\d.]+)\s*ms',r.stdout)
        if r.returncode==0 and match:
            return dict(state='up',target=ip,rtt_ms=float(match[1]),message='ICMP có phản hồi')
        if r.returncode==1:
            return dict(state='down',target=ip,rtt_ms=None,message='Không có phản hồi ICMP')
        return dict(state='error',target=ip,rtt_ms=None,message='Không chạy được ICMP trên PC')
    except (OSError,subprocess.TimeoutExpired):
        return dict(state='error',target=ip,rtt_ms=None,message='Lệnh ping không khả dụng hoặc quá hạn')


class SystemMonitor:
    def __init__(self):
        self.lock=threading.Lock();self.state=None;self.updated_at=0.
        self.history=deque(maxlen=120);self.events=deque(maxlen=80)
        self.pings=deque(maxlen=60);self.previous_host=None;self.previous_health=None
        self.last_ip=None;self.started=False
        self.logger=None;self.last_logged=0.

    def host(self):
        try:
            values=list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
            total=sum(values);idle=values[3]+values[4];cpu=None
            if self.previous_host:
                dt=total-self.previous_host[0];di=idle-self.previous_host[1]
                if dt>0 and 0<=di<=dt:cpu=round(100*(dt-di)/dt,1)
            self.previous_host=(total,idle)
            mem={k:int(v) for k,v in re.findall(r'^(\w+):\s+(\d+)',Path('/proc/meminfo').read_text(),re.M)}
            disk=shutil.disk_usage(Path(__file__).parent)
            return dict(cpu_percent=cpu,memory_total_kb=mem.get('MemTotal'),memory_available_kb=mem.get('MemAvailable'),
                        cpu_count=os.cpu_count(),disk_available_bytes=disk.free)
        except (OSError,ValueError,IndexError):return {}

    def sample(self,pool):
        paths={'board':'/api/telemetry','wifi':'/api/wifi','camera':'/api/camera','tof':'/api/status','serial':'/api/ports'}
        futures={key:pool.submit(fetch,path) for key,path in paths.items()}
        data={};errors={}
        for key,future in futures.items():
            try:data[key]=future.result()
            except (OSError,ValueError,TypeError):errors[key]='Không kết nối được cầu dữ liệu'
        board=data.get('board') or {};b=board.get('data') or {};camera=data.get('camera') or {}
        ip=b.get('ip') if board.get('fresh') else None
        ip=ip or camera.get('ip') or (data.get('wifi') or {}).get('ip')
        ping_job=pool.submit(ping,ip)
        gateway_job=pool.submit(ping,b.get('gateway'))
        current_ping=ping_job.result();gateway_ping=gateway_job.result()
        if ip!=self.last_ip:
            old_ip=self.last_ip;self.pings.clear();self.last_ip=ip
            if old_ip is not None:
                with self.lock:self.events.append(dict(at=time.time(),message=f'IP mạch thay đổi: {old_ip} → {ip or "chưa rõ"}'))
        if current_ping['state'] in ('up','down'):self.pings.append(current_ping['rtt_ms'])
        good=[r for r in self.pings if r is not None]
        current_ping.update(samples=len(self.pings),loss_percent=round(100*(len(self.pings)-len(good))/len(self.pings),1) if self.pings else None,
                            min_ms=min(good) if good else None,avg_ms=round(statistics.mean(good),1) if good else None,
                            max_ms=max(good) if good else None,jitter_ms=round(statistics.pstdev(good),1) if good else None)
        tof=data.get('tof') or {};now=time.time()
        health=(board.get('fresh',False),current_ping['state'],camera.get('ready',False),tof.get('state'))
        with self.lock:
            changed=health!=self.previous_health
            if changed:
                self.events.append(dict(at=now,message=f"UART telemetry: {'mới' if health[0] else 'cũ/mất'} · ping: {health[1]} · RTSP: {'sẵn sàng' if health[2] else 'mất nguồn'} · ToF: {health[3] or 'chưa rõ'}"))
                self.previous_health=health
            memory=b.get('memory') or {}
            self.history.append(dict(at=now,cpu=b.get('cpu_percent') if board.get('fresh') else None,
                                     ram_used_percent=100*memory['used_kb']/memory['total_kb'] if board.get('fresh') and memory.get('total_kb') and memory.get('used_kb') is not None else None,
                                     ping_ms=current_ping['rtt_ms'],rssi=(b.get('wireless') or {}).get('rssi_dbm') if board.get('fresh') else None))
            self.state=dict(**data,ping=current_ping,gateway_ping=gateway_ping,host=self.host(),errors=errors,collected_at=now)
            self.updated_at=time.monotonic()
            if self.logger and (changed or now-self.last_logged>=15):
                summary=dict(at=now,boot_id=b.get('boot_id'),uptime_s=b.get('uptime_s'),
                    board_fresh=board.get('fresh'),cpu_percent=b.get('cpu_percent'),memory=b.get('memory'),
                    wireless=b.get('wireless'),temperature_c=b.get('temperature_c'),network=b.get('network'),
                    ping=current_ping,gateway_ping=gateway_ping,rtsp_ready=camera.get('ready'),
                    camera_fps=(b.get('camera') or {}).get('fps'),tof_state=tof.get('state'),tof_hz=tof.get('delivery_hz'),
                    kernel_events=b.get('kernel_events'),errors=errors)
                self.logger.info(json.dumps(summary,ensure_ascii=False));self.last_logged=now


    def run(self):
        try:
            output=Path(__file__).resolve().parent/'outputs';output.mkdir(exist_ok=True)
            self.logger=logging.getLogger('v851s-system-diagnostics');self.logger.setLevel(logging.INFO)
            if not self.logger.handlers:
                handler=RotatingFileHandler(output/'system-diagnostics.jsonl',maxBytes=2*1024*1024,backupCount=3)
                handler.setFormatter(logging.Formatter('%(message)s'));self.logger.addHandler(handler)
        except OSError:self.logger=None
        with ThreadPoolExecutor(max_workers=5,thread_name_prefix='diagnostics') as pool:
            while True:
                start=time.monotonic()
                try:self.sample(pool)
                except Exception as exc:
                    # A diagnostic parse failure must not stop video/ToF workers.
                    with self.lock:self.events.append(dict(at=time.time(),message='Không thu được một mẫu chẩn đoán ('+type(exc).__name__+'); đang thử lại'))
                time.sleep(max(.2,3-(time.monotonic()-start)))

    def start(self):
        if not self.started:
            self.started=True;threading.Thread(target=self.run,daemon=True,name='system-monitor').start()

    def snapshot(self):
        with self.lock:
            age=time.monotonic()-self.updated_at if self.updated_at else None
            return dict(data=self.state,age_s=age,fresh=age is not None and age<10,
                        history=list(self.history),events=list(self.events))


MONITOR=SystemMonitor()
