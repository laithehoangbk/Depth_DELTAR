"""Collect bounded benchmark and hardware output files over the existing UART.

Run through a Docker container with the serial device, as with board_camera.py.
ToF is stopped only during transfer and restored in finally.
"""
import base64
import gzip
import hashlib
import os
from pathlib import Path
import re
import time

import board_camera as board
import board_serial

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "logs/npu-board"
FILES = {
    "/run/npu-benchmark.jsonl": "benchmark.jsonl",
    "/run/camera-rtsp.json": "camera-status.json",
    **{f"/mnt/UDISK/npu/output{i}.bin": f"output{i}.bin" for i in range(6)},
}


def download(fd, source, destination):
    packed_path = "/tmp/npu-transfer.gz"
    reply = board.command(fd, f"/mnt/UDISK/npu/uart_file pack {source} {packed_path}")
    match = re.search(rb"__CAM_FILE_SIZE__=(\d+)", reply)
    if not match:
        raise ValueError("Missing compressed size: " + source)
    size = int(match[1]); packed = bytearray()
    for offset in range(0, size, 1536):
        count = min(1536, size-offset)
        reply = board.command(fd, "printf '\\n__NPU_DATA__\\n'; "
                              f"/mnt/UDISK/npu/uart_file encode {packed_path} {offset} {count}")
        marker = re.search(rb"\r?\n__NPU_DATA__\r?\n", reply)
        if marker is None:
            raise ValueError("Missing transfer marker")
        block = base64.b64decode(b"".join(reply[marker.end():].split()), validate=True)
        if len(block) != count:
            raise ValueError("Truncated transfer")
        packed.extend(block)
    data = gzip.decompress(packed)
    remote_hash = board.command(fd, "md5sum " + source)
    if hashlib.md5(data).hexdigest().encode() not in remote_hash:
        raise ValueError("Checksum mismatch: " + source)
    destination.write_bytes(data)
    print(f"[INFO] Verified {destination.name}: {len(data)} bytes", flush=True)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    board_serial.PORT = os.environ.get("CAMERA_PORT", "/dev/ttyACM0")
    fd = board_serial.open_port()
    try:
        os.write(fd, b"\r"); time.sleep(.2)
        board.command(fd, "", check=False)
        board.command(fd, 'for NPU_INIT in /etc/init.d/*tof*; do test ! -f "$NPU_INIT" || sh "$NPU_INIT" stop; done')
        try:
            for source, name in FILES.items():
                download(fd, source, OUTPUT / name)
        finally:
            board.command(fd, 'for NPU_INIT in /etc/init.d/*tof*; do test ! -f "$NPU_INIT" || sh "$NPU_INIT" start; done')
    finally:
        board_serial.close_port(fd)


if __name__ == "__main__":
    main()
