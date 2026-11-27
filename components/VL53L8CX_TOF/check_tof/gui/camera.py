"""Local MediaMTX API and WHEP proxy; video stays H.264 end to end."""
import ipaddress
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

API = 'http://127.0.0.1:9997'
WHEP = 'http://127.0.0.1:8889'
LOCK = threading.Lock()
SOURCE_FILE = '/logs/camera-source.json'
DISCOVERY_PORT = 8516
SOURCE_LOCK = threading.Lock()
SOURCE = {'ip': '', 'encoder': {}, 'last_seen': 0.0}


def remember(ip, encoder=None):
    ipaddress.IPv4Address(ip)
    with SOURCE_LOCK:
        changed = SOURCE['ip'] != ip
        SOURCE['ip'] = ip
        if encoder is not None:
            SOURCE.update(encoder=encoder, last_seen=time.monotonic())
    if changed:
        try:
            with open(SOURCE_FILE + '.tmp', 'w') as output:
                json.dump({'ip': ip}, output)
            os.replace(SOURCE_FILE + '.tmp', SOURCE_FILE)
        except OSError:
            pass


def receive_beacon(data, address):
    record = json.loads(data)
    if not isinstance(record, dict) or record.get('codec') != 'h264':
        raise ValueError('Not a camera beacon')
    for key in ('width', 'height', 'target_fps', 'frames'):
        if type(record.get(key)) is not int or record[key] < (0 if key == 'frames' else 1):
            raise ValueError('Invalid camera beacon')
    remember(address[0], record)


def api(path, payload=None):
    request = urllib.request.Request(API + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method='PATCH' if payload is not None else 'GET',
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=2) as response:
        body = response.read(65536)
        return json.loads(body) if body else {}


def status(wifi):
    with SOURCE_LOCK:
        source = dict(SOURCE)
    # A failed/old UART poll must never overwrite a newer camera IP after DHCP.
    # Compare observation times, not just the age of the camera beacon.
    now = time.monotonic()
    wifi_age = wifi.get('age_s')
    wifi_fresh = (wifi.get('state') == 'connected' and isinstance(wifi_age, (int, float))
                  and 0 <= wifi_age < 45 and now - wifi_age > source['last_seen'])
    if wifi.get('ip') and now - source['last_seen'] > 15 and wifi_fresh:
        remember(wifi['ip'])
        source['ip'] = wifi['ip']
    ip = source['ip']
    try:
        if ip:
            ipaddress.IPv4Address(ip)
            with LOCK:
                desired = f'rtsp://{ip}:8554/camera'
                configured = api('/v3/config/paths/get/camera')
                if configured.get('source') != desired:
                    api('/v3/config/paths/patch/camera', {'source': desired})
        state = api('/v3/paths/get/camera')
        return {'ready': bool(state.get('ready')), 'ip': ip,
                'rtsp_url': f'rtsp://{ip}:8554/camera' if ip else '',
                'tracks': state.get('tracks', []), 'encoder': source['encoder'],
                'heartbeat_age_s': round(time.monotonic() - source['last_seen'], 1) if source['last_seen'] else None,
                'message': 'RTSP đã sẵn sàng' if state.get('ready') else 'Đang chờ RTSP từ V851S'}
    except (OSError, ValueError, urllib.error.URLError):
        return {'ready': False, 'ip': ip, 'message': 'Chưa kết nối được dịch vụ video trên PC'}


def is_whep(path):
    return re.fullmatch(r'/camera/whep(?:/[a-zA-Z0-9_-]+)?', path) is not None


def proxy(handler):
    origin = handler.headers.get('Origin')
    if origin and origin not in ('http://localhost:8515', 'http://127.0.0.1:8515'):
        handler._send(403, b'Invalid origin', 'text/plain')
        return
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        if not 0 <= length <= 65536:
            raise ValueError('Invalid size')
        body = handler.rfile.read(length) if length else None
        headers = {key: handler.headers[key] for key in ('Content-Type', 'If-Match') if handler.headers.get(key)}
        request = urllib.request.Request(WHEP + handler.path, data=body, method=handler.command, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=12)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = response.read(131072)
            handler.send_response(response.status)
            for key in ('Content-Type', 'ETag', 'Accept-Patch', 'Link'):
                if response.headers.get(key):
                    handler.send_header(key, response.headers[key])
            location = response.headers.get('Location')
            if location:
                handler.send_header('Location', urllib.parse.urlsplit(location).path)
            handler.send_header('Content-Length', str(len(data)))
            handler.send_header('Cache-Control', 'no-store')
            handler.end_headers()
            handler.wfile.write(data)
    except (OSError, ValueError, urllib.error.URLError):
        handler.close_connection = True
        handler._send(502, b'Video bridge unavailable', 'text/plain')


def monitor(wifi_snapshot, stop):
    # Independent camera discovery continues when USB/ToF is unavailable.
    try:
        with open(SOURCE_FILE) as saved:
            remember(json.load(saved)['ip'])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        listener.bind(('0.0.0.0', DISCOVERY_PORT))
        listener.settimeout(.5)
        next_sync = 0
        while not stop.is_set():
            try:
                data, address = listener.recvfrom(8192)
                receive_beacon(data, address)
            except (socket.timeout, ValueError, TypeError, UnicodeError):
                pass
            if time.monotonic() >= next_sync:
                status(wifi_snapshot())
                next_sync = time.monotonic() + 5
    except OSError as error:
        print(f'[ERROR] Camera discovery: {error}', flush=True)
        while not stop.is_set():
            status(wifi_snapshot())
            stop.wait(5)
    finally:
        listener.close()
