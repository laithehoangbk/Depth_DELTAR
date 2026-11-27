"""Temporarily replace camera VIPLite ownership with full-video NPU inference."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "Firmware"))
sys.path.insert(0, str(HERE))
import board_camera
import board_serial

SERVER = HERE / "build/pinet-video/pinet_stream_server"
BOARD_SERVER = "/mnt/UDISK/npu/pinet_stream_server"
HTTP_BASE = os.environ.get("PINET_VIDEO_HTTP", "http://10.10.60.13:8521")
PORT = os.environ.get("CAMERA_PORT", "/dev/ttyACM0")


def open_board():
    board_serial.PORT = PORT
    fd = board_serial.open_port()
    os.write(fd, b"\x03\r")
    time.sleep(.3)
    board_camera.command(fd, "", check=False)
    return fd


def run():
    expected = hashlib.md5(SERVER.read_bytes()).hexdigest()
    fd = open_board()
    camera_stopped = False
    try:
        board_camera.command(fd, "if [ -f /mnt/UDISK/npu/pinet-video-server.pid ]; then "
                             "kill $(cat /mnt/UDISK/npu/pinet-video-server.pid) 2>/dev/null || true; fi")
        board_camera.command(fd, "/etc/init.d/S99camerartsp stop", timeout=45)
        camera_stopped = True
        remote = BOARD_SERVER + ".new"
        board_camera.command(fd, f"wget -q -O {remote} {HTTP_BASE}/pinet_stream_server", timeout=60)
        if expected.encode() not in board_camera.command(fd, "md5sum " + remote):
            raise RuntimeError("PiNet stream server checksum mismatch")
        board_camera.command(fd, f"chmod 755 {remote} && mv {remote} {BOARD_SERVER}")
        board_camera.command(fd, f"rm -f /mnt/UDISK/npu/pinet-video-server.log; "
                             f"{BOARD_SERVER} </dev/null >/mnt/UDISK/npu/pinet-video-server.log 2>&1 & "
                             "echo $! >/mnt/UDISK/npu/pinet-video-server.pid; "
                             "i=0; while ! netstat -lnt 2>/dev/null | grep -q ':8556'; do "
                             "i=$((i+1)); [ $i -lt 10 ] || { cat /mnt/UDISK/npu/pinet-video-server.log; exit 1; }; sleep 1; done; "
                             "cat /mnt/UDISK/npu/pinet-video-server.log", timeout=20)
    except Exception:
        try:
            if camera_stopped:
                board_camera.command(fd, "/etc/init.d/S99camerartsp start", timeout=45, check=False)
        finally:
            board_serial.close_port(fd)
        raise
    board_serial.close_port(fd)

    try:
        result = subprocess.run([sys.executable, str(HERE / "run_pinet_video.py")], check=False)
        if result.returncode:
            raise RuntimeError(f"Video inference client exited with code {result.returncode}")
    finally:
        fd = open_board()
        try:
            board_camera.command(fd, "if [ -f /mnt/UDISK/npu/pinet-video-server.pid ]; then "
                                   "p=$(cat /mnt/UDISK/npu/pinet-video-server.pid); i=0; "
                                   "while kill -0 $p 2>/dev/null && [ $i -lt 10 ]; do i=$((i+1)); sleep 1; done; "
                                   "kill $p 2>/dev/null || true; rm -f /mnt/UDISK/npu/pinet-video-server.pid; fi; "
                                   "/etc/init.d/S99camerartsp start", timeout=45, check=False)
            time.sleep(5)
            board_camera.display(board_camera.command(fd,
                "cat /etc/camera-rtsp.detector; cat /run/camera-rtsp.json 2>/dev/null", check=False))
        finally:
            board_serial.close_port(fd)


if __name__ == "__main__":
    run()
