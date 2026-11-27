"""Install TriLiteNet and the camera runtime over the board Wi-Fi/UART link."""
import hashlib
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "Firmware"))
import board_serial
import board_camera

STAGING = HERE / "build/trilitenet-deploy"
MODEL = ROOT / "NPUWork/TriLiteNet-Base/laneonly/trilitenet_base_1x3x480x640_uint8_v851s.nb"
HTTP_BASE = os.environ.get("TRILITENET_HTTP_BASE", "http://10.10.60.13:8521")
PORT = os.environ.get("CAMERA_PORT", "/dev/ttyACM0")


def md5(path):
    return hashlib.md5(path.read_bytes()).hexdigest()


def install_file(fd, local, remote):
    staged = remote + ".new"
    board_camera.command(fd, f"wget -q -O {staged} {HTTP_BASE}/{local.name}", timeout=90)
    expected = md5(local)
    if expected.encode() not in board_camera.command(fd, "md5sum " + staged):
        raise RuntimeError(f"Checksum mismatch while transferring {local.name}")
    board_camera.command(fd, f"mv {staged} {remote}")
    print(f"[INFO] Installed {local.name} md5={expected}", flush=True)


def main():
    STAGING.mkdir(parents=True, exist_ok=True)
    camera = HERE / "build/camera_rtsp"
    supervisor = HERE / "service/supervise"
    staged = [(MODEL, STAGING / "trilitenet_base.nb"),
              (camera, STAGING / "camera_rtsp"),
              (supervisor, STAGING / "supervise")]
    for source, destination in staged:
        destination.write_bytes(source.read_bytes())

    board_serial.PORT = PORT
    fd = board_serial.open_port()
    stopped = False
    try:
        os.write(fd, b"\x03\r")
        time.sleep(.3)
        board_camera.command(fd, "", check=False)
        board_camera.display(board_camera.command(fd, "df -k /mnt/UDISK; cat /proc/meminfo"))
        board_camera.command(fd, "/etc/init.d/S99camerartsp stop", timeout=45)
        stopped = True
        board_camera.command(fd, "mkdir -p /mnt/UDISK/npu")
        board_camera.command(fd, "test -e /usr/bin/camera_rtsp.pre-trilitenet || cp /usr/bin/camera_rtsp /usr/bin/camera_rtsp.pre-trilitenet")
        board_camera.command(fd, "test -e /usr/lib/camera-rtsp/supervise.pre-trilitenet || cp /usr/lib/camera-rtsp/supervise /usr/lib/camera-rtsp/supervise.pre-trilitenet")
        install_file(fd, staged[0][1], "/mnt/UDISK/npu/trilitenet_base.nb")
        install_file(fd, staged[1][1], "/mnt/UDISK/camera_rtsp.update")
        install_file(fd, staged[2][1], "/mnt/UDISK/supervise.update")
        board_camera.command(fd, "chmod 755 /mnt/UDISK/camera_rtsp.update && mv /mnt/UDISK/camera_rtsp.update /usr/bin/camera_rtsp.new && chmod 755 /usr/bin/camera_rtsp.new && mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp")
        board_camera.command(fd, "chmod 755 /mnt/UDISK/supervise.update && mv /mnt/UDISK/supervise.update /usr/lib/camera-rtsp/supervise.new && chmod 755 /usr/lib/camera-rtsp/supervise.new && mv /usr/lib/camera-rtsp/supervise.new /usr/lib/camera-rtsp/supervise")
        # Keep the proven mode active after installing the experimental model.
        board_camera.command(fd, "printf 'person\\n' > /etc/camera-rtsp.detector && rm -f /run/camera-rtsp.trilitenet-error /run/camera-rtsp.lane-error && sync")
        board_camera.display(board_camera.command(fd, "md5sum /usr/bin/camera_rtsp /mnt/UDISK/npu/trilitenet_base.nb; cat /etc/camera-rtsp.detector"))
        board_camera.display(board_camera.command(fd, "/etc/init.d/S99camerartsp start", timeout=45))
        stopped = False
        deadline = time.monotonic() + 75
        last = b""
        while time.monotonic() < deadline:
            time.sleep(3)
            last = board_camera.command(fd, "cat /run/camera-rtsp.json 2>/dev/null; cat /run/camera-rtsp-service.log 2>/dev/null", check=False)
            text = last.decode(errors="replace")
            if '"mode":"person"' in text and '"phase":"running"' in text:
                print("[INFO] Camera service is running in the safe person mode; select TriLiteNet from web to evaluate it", flush=True)
                break
            if '"error":"' in text and '"error":""' not in text:
                print("[WARNING] Camera service reported an error during startup", flush=True)
                break
        board_camera.display(last)
        board_camera.display(board_camera.command(fd, "tail -80 /tmp/camera-rtsp.log 2>/dev/null", check=False))
    finally:
        try:
            if stopped:
                board_camera.display(board_camera.command(fd, "/etc/init.d/S99camerartsp start", timeout=45))
        finally:
            board_serial.close_port(fd)


if __name__ == "__main__":
    main()
