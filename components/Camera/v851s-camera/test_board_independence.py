"""Run with exclusive UART access; restore both services even on failure."""
import json
import hashlib
import os
from pathlib import Path
import re
import select
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / 'Firmware'))
import board_serial


def main():
    board_serial.PORT = os.environ['CAMERA_PORT']
    fd = board_serial.open_port()
    pending = b''
    count = 0
    sequence = 0
    results = []
    touched = []
    raw = (HERE / 'logs/independence-uart.log').open('wb')

    def read(seconds):
        nonlocal pending, count
        deadline = time.monotonic() + seconds
        data = b''
        while time.monotonic() < deadline:
            if not select.select([fd], [], [], min(.1, max(0, deadline-time.monotonic())))[0]:
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                raise OSError('UART disconnected')
            raw.write(chunk); raw.flush()
            data += chunk
            pending += chunk
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                position = line.find(b'F,')
                if position >= 0 and len(line[position:].strip().split(b',')) == 68:
                    count += 1
        return data

    def command(text):
        nonlocal sequence
        sequence += 1
        marker = f'__INDEPENDENCE_{sequence}__='
        os.write(fd, (text + "; printf '\\n" + marker + "%s\\n' \"$?\"\r").encode())
        pattern = re.compile(rb'\r?\n'+marker.encode()+rb'(\d+)\r?\n')
        output = b''
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            output += read(.2)
            match = pattern.search(output)
            if match:
                if int(match[1]):
                    raise RuntimeError('Command failed: ' + text)
                return output
        raise TimeoutError('Command timed out: ' + text)

    def camera():
        with urllib.request.urlopen('http://127.0.0.1:9997/v3/paths/get/camera', timeout=3) as response:
            return json.load(response)

    try:
        if os.environ.get('WAIT_FOR_BOOT') == '1':
            print('Armed: waiting for reset and first ToF frame.', flush=True)
            deadline = time.monotonic()+300
            while not count and time.monotonic()<deadline:
                read(.2)
            if not count:
                raise TimeoutError('No boot/ToF data')
            read(10) # Let boot finish and DHCP obtain an address.
        command(':')
        if os.environ.get('TOF_UPDATE_URL'):
            url = os.environ['TOF_UPDATE_URL']
            if url != 'http://10.10.60.13:8520/check_tof_v851s':
                raise ValueError('Review deployment URL before changing it')
            digest = hashlib.md5((HERE.parent.parent/'VL53L8CX_TOF/check_tof/v851s/build/check_tof_v851s').read_bytes()).hexdigest()
            command('wget -O /tmp/check_tof_v851s.new '+url)
            assert digest.encode() in command('md5sum /tmp/check_tof_v851s.new'), 'ToF update checksum mismatch'
            command('cp /tmp/check_tof_v851s.new /usr/bin/check_tof_v851s.new && chmod 755 /usr/bin/check_tof_v851s.new && cp /usr/bin/check_tof_v851s /usr/bin/check_tof_v851s.previous')
            touched.append('S99checktof')
            command('/etc/init.d/S99checktof stop')
            command('mv /usr/bin/check_tof_v851s.new /usr/bin/check_tof_v851s && sync && /etc/init.d/S99checktof start')
            print('ToF fail-fast binary installed and verified:',digest,flush=True)
        address = command('ip -4 addr show wlan0')
        ip = re.search(rb'\binet (\d+\.\d+\.\d+\.\d+)/', address)
        assert ip, 'Board Wi-Fi IP not available'
        request = urllib.request.Request('http://127.0.0.1:9997/v3/config/paths/patch/camera',
            data=json.dumps({'source':f'rtsp://{ip[1].decode()}:8554/camera'}).encode(),
            headers={'Content-Type':'application/json'},method='PATCH')
        with urllib.request.urlopen(request,timeout=3):
            pass
        touched.append('S99camerartsp')
        command('/etc/init.d/S99camerartsp stop')
        before = count
        read(12)
        results.append({'phase': 'camera_stopped', 'tof_frames_12s': count-before})
        assert count-before >= 120, results[-1]
        command('/etc/init.d/S99camerartsp start')
        deadline = time.monotonic()+25
        while time.monotonic() < deadline:
            read(1)
            if camera().get('ready'):
                break
        assert camera().get('ready'), 'Camera did not recover'
        touched.append('S99checktof')
        command('/etc/init.d/S99checktof stop')
        read(1)
        before = count
        first = camera()
        (HERE/'logs/tof-stopped.signal').write_text('ready')
        read(15)
        last = camera()
        results.append({'phase':'tof_stopped', 'tof_frames_15s':count-before,
                        'camera_ready':last.get('ready'),
                        'camera_bytes_15s':last.get('bytesReceived',0)-first.get('bytesReceived',0)})
        assert count == before and last.get('ready') and results[-1]['camera_bytes_15s'] > 10000, results[-1]
    except (OSError, RuntimeError, TimeoutError, AssertionError) as error:
        results.append({'test_error':str(error)})
        raise
    finally:
        for service in reversed(touched):
            try:
                command('/etc/init.d/'+service+' start')
            except (OSError, RuntimeError, TimeoutError) as error:
                results.append({'restore_error':str(error)})
        raw.close()
        board_serial.close_port(fd)
        (HERE/'logs/independence-result.json').write_text(json.dumps(results,indent=2))
        print(json.dumps(results,indent=2),flush=True)


if __name__ == '__main__':
    main()
