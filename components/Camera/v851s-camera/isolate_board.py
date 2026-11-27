"""Record raw UART during a controlled camera/ToF test without Wi-Fi traffic."""
import os
from pathlib import Path
import select
import sys
import time
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / 'Firmware'))
import board_serial
board_serial.PORT = os.environ['CAMERA_PORT']
fd = board_serial.open_port()
started = time.monotonic()
phase = 0
last_frame = started
frames = 0
with (HERE / 'logs/isolation-uart.log').open('wb') as output:
    try:
        os.write(fd, b'\x03\rwpa_cli -p/etc/wifi/wpa_supplicant/sockets -i wlan0 disconnect; ip link set wlan0 down; printf "\\n__WIFI_DOWN__\\n"\r')
        while time.monotonic() - started < 160:
            if select.select([fd], [], [], .2)[0]:
                data = os.read(fd, 65536)
                output.write(data); output.flush()
                count = data.count(b'F,')
                if count:
                    frames += count; last_frame = time.monotonic()
            elapsed = time.monotonic() - started
            if elapsed > 80 and phase == 0:
                print(f'80s: frames={frames}, age={time.monotonic()-last_frame:.1f}s', flush=True)
                os.write(fd, b'cat /run/camera-rtsp.json; cat /proc/uptime; cat /proc/meminfo; printf "\\n__ISOLATION_STATUS__\\n"\r')
                phase = 1
            if elapsed > 100 and phase == 1:
                os.write(fd, b'ip link set wlan0 up; wpa_cli -p/etc/wifi/wpa_supplicant/sockets -i wlan0 reconnect; printf "\\n__WIFI_RESTORED__\\n"\r')
                phase = 2
        print(f'160s: frames={frames}, age={time.monotonic()-last_frame:.1f}s', flush=True)
    finally:
        os.close(fd)
