"""Install and verify the 640x640 sign NBG using the existing exclusive UART helper.

Run in the board Docker environment with CAMERA_PORT set. The web UART owner
must be stopped while this runs. Staging uses UDISK because /tmp is RAM-backed.
"""
import hashlib
import os
from pathlib import Path
import time

import board_camera as board
import board_serial
import collect_npu

HERE = Path(__file__).resolve().parent
STAGING = HERE / 'build/npu-deploy'
OUTPUT = HERE / 'logs/sign-board'
HTTP = os.environ.get('SIGN_HTTP_URL', 'http://10.10.60.13:8521')


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    board_serial.PORT = os.environ.get('CAMERA_PORT', '/dev/ttyACM0')
    fd = board_serial.open_port()
    stopped = False
    try:
        os.write(fd, b'\x03\r')
        time.sleep(.3)
        board.command(fd, '', check=False)
        board.display(board.command(fd, 'df -k /mnt/UDISK; cat /proc/meminfo'))
        board.command(fd, '/etc/init.d/S99camerartsp stop', timeout=40)
        stopped = True
        board.command(fd, 'mkdir -p /mnt/UDISK/npu')
        # Preserve the lane-aware installation once, including its supervisor.
        board.command(fd, 'test -e /usr/bin/camera_rtsp.pre-sign || cp /usr/bin/camera_rtsp /usr/bin/camera_rtsp.pre-sign')
        board.command(fd, 'test -e /usr/lib/camera-rtsp/supervise.pre-sign || cp /usr/lib/camera-rtsp/supervise /usr/lib/camera-rtsp/supervise.pre-sign')
        for name in ('yolo8n_sign.nb', 'sign_input.bin', 'yolo_test'):
            target = '/mnt/UDISK/npu/' + name
            board.command(fd, f'wget -q -O {target}.new {HTTP}/{name}', timeout=60)
            digest = hashlib.md5((STAGING/name).read_bytes()).hexdigest()
            if digest.encode() not in board.command(fd, 'md5sum ' + target + '.new'):
                raise RuntimeError('Checksum mismatch: ' + name)
            board.command(fd, f'mv {target}.new {target}')
            print('[INFO] Installed and verified ' + name, flush=True)
        board.command(fd, 'chmod 755 /mnt/UDISK/npu/yolo_test')
        run = 'NPU_TEST_SIGN=1 NPU_MODEL=/mnt/UDISK/npu/yolo8n_sign.nb '
        run += 'NPU_TEST_INPUT=/mnt/UDISK/npu/sign_input.bin NPU_DUMP=1 '
        run += 'NPU_DUMP_PREFIX=/mnt/UDISK/npu/sign-output /mnt/UDISK/npu/yolo_test'
        board.command(fd, run + ' > /mnt/UDISK/npu/sign-test.log 2>&1', timeout=60)
        board.display(board.command(fd, 'cat /mnt/UDISK/npu/sign-test.log'))
        board.command(fd, 'for SIGN_INIT in /etc/init.d/*tof*; do test ! -f "$SIGN_INIT" || sh "$SIGN_INIT" stop; done')
        try:
            for i in range(6):
                collect_npu.download(fd, f'/mnt/UDISK/npu/sign-output{i}.bin', OUTPUT/f'output{i}.bin')
            collect_npu.download(fd, '/mnt/UDISK/npu/sign-test.log', OUTPUT/'standalone.log')
        finally:
            board.command(fd, 'for SIGN_INIT in /etc/init.d/*tof*; do test ! -f "$SIGN_INIT" || sh "$SIGN_INIT" start; done')
        for name, target in (('camera_rtsp', '/usr/bin/camera_rtsp'),
                             ('supervise-sign', '/usr/lib/camera-rtsp/supervise')):
            staged = '/mnt/UDISK/npu/' + name + '.update'
            board.command(fd, f'wget -q -O {staged} {HTTP}/{name}', timeout=60)
            digest = hashlib.md5((STAGING/name).read_bytes()).hexdigest()
            if digest.encode() not in board.command(fd, 'md5sum ' + staged):
                raise RuntimeError('Checksum mismatch: ' + name)
            board.command(fd, f'cp {staged} {target}.new && chmod 755 {target}.new && mv {target}.new {target}')
            board.command(fd, 'rm -f ' + staged)
        board.command(fd, "printf 'sign\\n' > /etc/camera-rtsp.detector")
        board.command(fd, 'rm -f /run/camera-rtsp.sign-error /run/camera-rtsp.lane-error && sync')
    finally:
        try:
            if stopped:
                board.display(board.command(fd, '/etc/init.d/S99camerartsp start'))
        finally:
            board_serial.close_port(fd)


if __name__ == '__main__':
    main()
