"""Copy the ARM sensor reader into board RAM and check its sensor ID."""

import hashlib
from pathlib import Path

from serial_console import close_port, open_port, command


BINARY_PATH = Path(__file__).resolve().parent / "build/check_tof_v851s"
TARGET_PATH = "/tmp/check_tof_v851s"
CHUNK_SIZE = 64


def main():
    data = BINARY_PATH.read_bytes()
    print(f"Uploading {len(data)} bytes; host SHA256 {hashlib.sha256(data).hexdigest()}", flush=True)
    fd = open_port()
    try:
        command(fd, "")
        command(fd, ": > " + TARGET_PATH)
        for start in range(0, len(data), CHUNK_SIZE):
            chunk = data[start:start + CHUNK_SIZE]
            escaped = "".join(f"\\{byte:03o}" for byte in chunk)
            command(fd, "printf '" + escaped + "' >> " + TARGET_PATH)
            if start % 8192 == 0:
                print(f"Transferred {start + len(chunk)}/{len(data)} bytes", flush=True)
        command(fd, "chmod +x " + TARGET_PATH)
        response = command(fd, TARGET_PATH + " /dev/i2c-2 probe; echo PROBE_EXIT:$?")
        print(response.decode(errors="replace"), flush=True)
        if b"PROBE_EXIT:0\r\n" not in response:
            raise RuntimeError("Sensor probe failed; check the serial response above")
        if b"device=0xf0 revision=0x0c" not in response:
            raise RuntimeError("Expected VL53L8CX IDs were not received")
    finally:
        close_port(fd)


if __name__ == "__main__":
    main()
