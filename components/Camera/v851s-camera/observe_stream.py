"""Capture UART/kernel evidence while the PC pulls the hardware RTSP stream."""
import json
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
board_serial.PORT = os.environ['CAMERA_PORT']
fd = board_serial.open_port()
started = time.monotonic()
stream_started = None
last_frame = started
next_report = 30
next_status = 10
frames = 0
ip = None
test_clock = int(os.environ.get('CAMERA_SDIO_CLOCK', '0'))
clock_requested = False
clock_ready = not test_clock
source_connected = False
buffer = b''
log_name = 'sdio25-uart.log' if test_clock else 'stream-uart.log'
with (HERE / 'logs' / log_name).open('wb') as output:
    try:
        print('UART capture armed; waiting for ToF after reset.', flush=True)
        while time.monotonic() - started < 900:
            if select.select([fd], [], [], .1)[0]:
                data = os.read(fd, 65536)
                output.write(data); output.flush()
                buffer = (buffer + data)[-8192:]
                count = data.count(b'F,')
                if count:
                    frames += count
                    last_frame = time.monotonic()
                    if stream_started is None:
                        stream_started = last_frame
                match = re.search(rb'\binet (\d+\.\d+\.\d+\.\d+)/', buffer)
                if match:
                    ip = match[1].decode()
                confirmation = re.search(rb'\n__SDIO_TEST_CLOCK__=(\d+)\r?\n', buffer)
                if confirmation and int(confirmation[1]) == test_clock:
                    if not clock_ready: print('SDIO clock confirmed:', test_clock, flush=True)
                    clock_ready = True
                if ip and clock_ready and not source_connected and stream_started is not None and (not test_clock or time.monotonic()-stream_started >= 60):
                    request = urllib.request.Request('http://127.0.0.1:9997/v3/config/paths/patch/camera',
                        data=json.dumps({'source':f'rtsp://{ip}:8554/camera'}).encode(),
                        headers={'Content-Type':'application/json'}, method='PATCH')
                    with urllib.request.urlopen(request, timeout=2) as response: print('RTSP source',ip,response.status,flush=True)
                    source_connected = True
            elapsed = time.monotonic() - started
            if test_clock and stream_started is not None and time.monotonic()-stream_started >= 5 and not clock_requested:
                os.write(fd, (f"\recho {test_clock} > /sys/kernel/debug/mmc1/clock && printf '\\n__SDIO_TEST_CLOCK__=' && cat /sys/kernel/debug/mmc1/clock; cat /sys/kernel/debug/mmc1/ios\r").encode())
                clock_requested = True
            if stream_started is not None and elapsed > next_status:
                os.write(fd, b'\rcat /run/camera-rtsp.json; cat /proc/uptime; ip -4 addr show wlan0\r')
                next_status = elapsed + 10
            if elapsed > next_report:
                print(f'{elapsed:.0f}s: frames={frames}, frame_age={time.monotonic()-last_frame:.1f}s',flush=True)
                next_report += 30
            if stream_started is not None:
                if time.monotonic() - last_frame > 30:
                    print('FAIL: no ToF for 30 seconds; UART evidence saved.', flush=True)
                    break
                if time.monotonic() - stream_started >= 600:
                    print('Observation complete: 600 seconds; inspect UART and RTSP logs.', flush=True)
                    break
    finally:
        board_serial.close_port(fd)
