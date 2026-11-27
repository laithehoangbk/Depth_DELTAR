"""UART helper. Configuration uses environment variables, without CLI parsing."""
import base64
import gzip
import hashlib
import os
from pathlib import Path
import re
import select
import shlex
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "Firmware"))
import board_serial

PORT = os.environ.get("CAMERA_PORT", "/dev/ttyACM1")
ACTION = os.environ.get("CAMERA_ACTION", "inspect")
TARGET = "/tmp/camera_capture"
PREFIX = "/tmp/camera-frame"
SEQUENCE = 0


def update_stream(fd):
    url = os.environ.get('CAMERA_UPDATE_URL', 'http://10.10.60.13:8520/camera_rtsp')
    digest = hashlib.md5((HERE / 'build/camera_rtsp').read_bytes()).hexdigest()
    # /tmp is tmpfs: staging a 2 MiB executable there can OOM a live NPU camera.
    staged = '/mnt/UDISK/camera_rtsp.update'
    try:
        display(command(fd, 'wget -O ' + staged + ' ' + shlex.quote(url), timeout=60))
        if digest.encode() not in command(fd, 'md5sum ' + staged):
            raise RuntimeError('Camera update checksum mismatch; current service preserved')
        command(fd, 'cp ' + staged + ' /usr/bin/camera_rtsp.new && chmod 755 /usr/bin/camera_rtsp.new && cp /usr/bin/camera_rtsp /usr/bin/camera_rtsp.previous')
        command(fd, '/etc/init.d/S99camerartsp stop', timeout=60)
        try:
            command(fd, 'mv /usr/bin/camera_rtsp.new /usr/bin/camera_rtsp && sync')
        finally:
            display(command(fd, '/etc/init.d/S99camerartsp start'))
        display(command(fd, 'md5sum /usr/bin/camera_rtsp'))
        display(command(fd, 'i=0; while [ ! -s /run/camera-rtsp.json ] && [ "$i" -lt 15 ]; do sleep 1; i=$((i+1)); done; /etc/init.d/S99camerartsp status', timeout=25))
    finally:
        command(fd, 'rm -f ' + staged, check=False)


def command(fd, text, timeout=30, check=True):
    global SEQUENCE
    SEQUENCE += 1
    marker = f"__CAM_DONE_{SEQUENCE}__="
    wire = (text or ":") + "; printf '\\n" + marker + "%s\\n' \"$?\"\r"
    os.write(fd, wire.encode())
    deadline = time.monotonic() + timeout
    response = bytearray()
    pattern = re.compile(rb"(?:\r?\n)" + marker.encode() + rb"(\d+)\r?\n")
    while time.monotonic() < deadline:
        if select.select([fd], [], [], 0.1)[0]:
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                continue
            if not chunk:
                # VMIN=0/VTIME>0 may return an empty read without a disconnect.
                continue
            response.extend(chunk)
            match = pattern.search(response)
            if match:
                body = bytes(response[:match.start()])
                if check and int(match[1]):
                    raise RuntimeError(f"Board command failed ({match[1].decode()}): " + body.decode(errors="replace"))
                return body
    raise TimeoutError(f"UART timeout: {text[:100]}")


def display(data):
    text = "\n".join(line for line in data.decode(errors="replace").splitlines()
                     if not line.startswith("F,") and not re.fullmatch(r"[-0-9,]+", line))
    print(text, flush=True)


def upload_helper(fd):
    helper = (HERE / "build/uart_file").read_bytes()
    command(fd, ": > /tmp/uart_file")
    for start in range(0, len(helper), 48):
        chunk = "".join(f"\\{byte:03o}" for byte in helper[start:start + 48])
        command(fd, "printf '" + chunk + "' >> /tmp/uart_file")
    if hashlib.md5(helper).hexdigest().encode() not in command(fd, "md5sum /tmp/uart_file"):
        raise RuntimeError("Transfer helper checksum mismatch")
    command(fd, "chmod 755 /tmp/uart_file")
    print("[INFO] UART transfer helper verified", flush=True)


def upload(fd):
    display(command(fd, "cat /sys/class/video4linux/*/name", check=False))
    upload_helper(fd)
    binary = (HERE / "build/camera_capture").read_bytes()
    packed = base64.b64encode(gzip.compress(binary, mtime=0))
    command(fd, ": > /tmp/camera-upload.b64")
    print(f"[INFO] Upload {len(binary)} binary bytes, {len(packed)} base64 bytes", flush=True)
    for start in range(0, len(packed), 128):
        chunk = packed[start:start + 128].decode("ascii")
        command(fd, "printf '%s' '" + chunk + "' >> /tmp/camera-upload.b64")
        if start % (128 * 200) == 0:
            print(f"[INFO] Upload {100 * start // len(packed)}%", flush=True)
    command(fd, "/tmp/uart_file unpack /tmp/camera-upload.b64 /tmp/camera_capture.new")
    digest = hashlib.md5(binary).hexdigest()
    response = command(fd, "md5sum /tmp/camera_capture.new")
    if digest.encode() not in response:
        raise RuntimeError("Uploaded binary checksum mismatch")
    command(fd, "chmod 755 /tmp/camera_capture.new && mv /tmp/camera_capture.new " + TARGET)
    command(fd, "rm -f /tmp/camera-upload.b64 /tmp/camera-upload.gz")
    print(f"[INFO] Binary verified MD5 {digest}", flush=True)


def download_image(fd, suffix):
    path = PREFIX + suffix
    packed_path = path + ".gz"
    body = command(fd, "/tmp/uart_file pack " + path + " " + packed_path)
    match = re.search(rb"\r?\n__CAM_FILE_SIZE__=(\d+)\r?\n", body)
    if not match:
        raise RuntimeError("Compressed image size missing")
    size = int(match[1])
    packed = bytearray()
    for offset in range(0, size, 1536):
        count = min(1536, size - offset)
        for attempt in range(3):
            body = command(fd, "printf '\\n__CAM_FILE_BEGIN__\\n'; /tmp/uart_file encode "
                           + packed_path + f" {offset} {count}")
            marker = re.search(rb"\r?\n__CAM_FILE_BEGIN__\r?\n", body)
            if not marker:
                continue
            payload = b"".join(body[marker.end():].split())
            try:
                chunk = base64.b64decode(payload, validate=True)
            except ValueError:
                continue
            if len(chunk) == count:
                packed.extend(chunk)
                break
        else:
            raise RuntimeError(f"Image block failed at {offset}")
        if offset % (1536 * 30) == 0:
            print(f"[INFO] Download {suffix}: {100 * offset // size}%", flush=True)
    data = gzip.decompress(packed)
    remote_hash = command(fd, "md5sum " + path)
    if hashlib.md5(data).hexdigest().encode() not in remote_hash:
        raise RuntimeError("Downloaded image checksum mismatch: " + suffix)
    output = HERE / "captures" / ("camera-frame" + suffix)
    output.parent.mkdir(exist_ok=True)
    output.write_bytes(data)
    print(f"[INFO] Downloaded {output.name}: {len(data)} bytes, checksum verified", flush=True)


def capture(fd):
    # Suspend the known vendor supervisor so it cannot reopen the camera.
    response = command(fd, "cat /sys/class/video4linux/*/name", check=False)
    display(response)
    rtsp = re.search(rb'\r?\n__RTSP_ACTIVE__\r?\n', command(fd,
        'test ! -s /run/camera-rtsp-supervisor.pid || { kill -0 $(cat /run/camera-rtsp-supervisor.pid) && echo __RTSP_ACTIVE__; }', check=False)) is not None
    try:
        if rtsp:
            command(fd, '/etc/init.d/S99camerartsp stop')
        else:
            command(fd, "CAM_SUP=$(cat /run/kidcam-supervisor.pid); CAM_APP=$(cat /run/kidcam-app.pid); "
                    "test -z \"$CAM_SUP\" || kill -STOP $CAM_SUP; "
                    "test -z \"$CAM_APP\" || kill -TERM $CAM_APP")
        # The supervisor is suspended only for this capture and never disabled.
        time.sleep(2)
        response = command(fd, TARGET + " > /tmp/camera-capture.log 2>&1; CAM_RC=$?; "
                           "cat /tmp/camera-capture.log; printf '\\n__CAM_CAPTURE_RC__=%s\\n' \"$CAM_RC\"", timeout=50)
        display(response)
        (HERE / "logs").mkdir(exist_ok=True)
        (HERE / "logs/board-capture.log").write_bytes(response)
        if not re.search(rb"\r?\n__CAM_CAPTURE_RC__=0\r?\n", response):
            raise RuntimeError("Capture failed; see logs/board-capture.log")
        # Resume the vendor service before the slower UART image transfer.
    finally:
        display(command(fd, "/etc/init.d/S99camerartsp start" if rtsp else "test -z \"$CAM_SUP\" || kill -CONT $CAM_SUP"))
    download_image(fd, ".ppm")
    download_image(fd, ".nv21")


def main():
    if ACTION not in ("inspect", "upload", "capture", "download", "command", "update"):
        raise ValueError("Unknown CAMERA_ACTION")
    board_serial.PORT = PORT
    fd = board_serial.open_port()
    try:
        os.write(fd, b"\x03\r")
        time.sleep(0.3)
        command(fd, "", check=False)
        if ACTION in ('upload', 'capture', 'download'):
            command(fd, "CAM_TOF=$(pidof check_tof_v851s); test -z \"$CAM_TOF\" || kill -STOP $CAM_TOF")
        if ACTION == "inspect":
            display(command(fd, "uname -a; ls /dev/video*; "
                            "cat /sys/class/video4linux/*/name; "
                            "sh /etc/init.d/S99kidcam status; pidof kidcam-bin check_tof_v851s; "
                            "ls /lib/libstdc++* /lib/libgcc* /usr/lib/libglog*; "
                            "tail -10 /tmp/kidcam.log", check=False))
        elif ACTION == "command":
            script = HERE / os.environ.get("CAMERA_BOARD_SCRIPT", "board_commands.sh")
            for line in script.read_text().splitlines():
                if line.strip() and not line.lstrip().startswith("#"):
                    display(command(fd, line, timeout=60, check=False))
        elif ACTION == "update":
            update_stream(fd)
        elif ACTION == "upload":
            upload(fd)
        elif ACTION == "download":
            upload_helper(fd)
            download_image(fd, ".ppm")
            download_image(fd, ".nv21")
        else:
            capture(fd)
    finally:
        try:
            if ACTION in ('upload', 'capture', 'download'):
                command(fd, "test -z \"$CAM_TOF\" || kill -CONT $CAM_TOF", timeout=5, check=False)
        finally:
            board_serial.close_port(fd)


if __name__ == "__main__":
    main()
