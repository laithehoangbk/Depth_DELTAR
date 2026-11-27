"""Reboot the board and verify unsolicited sensor frames before starting the PC web."""

import hashlib
import json
import os
from pathlib import Path
import re
import select
import time

from serial_console import close_port, open_port

LOG_DIR = Path("/logs")


def read_until(fd, predicate, timeout):
    output = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if select.select([fd], [], [], 0.1)[0]:
            try:
                output += os.read(fd, 65536)
            except BlockingIOError:
                continue
            if predicate(output):
                return output
    LOG_DIR.joinpath("autostart-timeout.log").write_bytes(output)
    raise RuntimeError("Timed out; received: " + output[-3000:].decode(errors="replace"))


def main():
    fd = open_port()
    try:
        os.write(fd, b"\r/etc/init.d/S99checktof stop; echo __PREBOOT__; cat /proc/sys/kernel/random/boot_id; echo __PREBOOT_END__\r")
        before_response = read_until(fd, lambda data: b"\r\n__PREBOOT_END__\r\n" in data, 15)
        before = re.search(rb"\r\n([0-9a-f-]{36})\r\n", before_response).group(1).decode()
        os.write(fd, b"sync; reboot\r")
        boot = read_until(fd, lambda data: len(re.findall(rb"(?:^|\n)F,", data)) >= 80, 55)
        LOG_DIR.joinpath("autostart-reboot-console.log").write_bytes(boot)
        lines = [line.strip() for line in boot.splitlines() if line.startswith(b"F,")]
        frames = [line.decode().split(",") for line in lines if len(line.split(b",")) == 68]
        if len(frames) < 50:
            raise RuntimeError("Not enough complete 64-zone frames after reboot")
        # Distinct marker lets diagnostic replies coexist with continuous frame output.
        diagnostic = (
            "echo __BOOT_CHECK_BEGIN__; cat /proc/sys/kernel/random/boot_id; "
            "/etc/init.d/S99checktof status; "
            "p=$(cat /tmp/check_tof-supervisor.pid); cat /proc/$p/status; "
            "md5sum /usr/bin/check_tof_v851s; echo __BOOT_CHECK_END__"
        )
        os.write(fd, (diagnostic + "\r").encode())
        result = read_until(fd, lambda data: b"\r\n__BOOT_CHECK_END__\r\n" in data, 10)
        LOG_DIR.joinpath("autostart-postboot-check.log").write_bytes(result)
        expected_md5 = hashlib.md5((Path(__file__).resolve().parent / "build/check_tof_v851s").read_bytes()).hexdigest().encode()
        if expected_md5 + b"  /usr/bin/check_tof_v851s" not in result:
            raise RuntimeError("Persistent executable checksum mismatch after reboot")
        after = re.search(rb"\r\n([0-9a-f-]{36})\r\n", result).group(1).decode()
        if before == after or b"check_tof supervisor running:" not in result:
            raise RuntimeError("Boot ID did not change or service is not running")
        if not re.search(rb"PPid:\s+1\r?\n", result):
            raise RuntimeError("Supervisor was not adopted by init")
        times = [int(frame[66]) for frame in frames]
        report = {
            "boot_id_before": before, "boot_id_after": after,
            "web_server_running_during_test": False,
            "automatic_frames_received": len(frames), "zones": 64,
            "acquisition_hz": (len(times) - 1) * 1e6 / (times[-1] - times[0]),
            "supervisor_parent_pid": 1,
        }
        LOG_DIR.joinpath("autostart-verification.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2), flush=True)
    finally:
        close_port(fd)


if __name__ == "__main__":
    main()
