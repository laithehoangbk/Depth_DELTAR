"""Install persistent files on the verified Tina overlay; do not start yet."""

import hashlib
from pathlib import Path

from serial_console import close_port, open_port, command

HERE = Path(__file__).resolve().parent
FILES = [
    (HERE / "build/check_tof_v851s", "/usr/bin/check_tof_v851s"),
    (HERE / "service/supervise", "/usr/lib/check_tof/supervise"),
    (HERE / "service/check_tof.init", "/etc/init.d/S99checktof"),
]


def checked(fd, text):
    response = command(fd, text + "; echo __INSTALL_RC__:$?")
    if b"\r\n__INSTALL_RC__:0\r\n" not in response:
        raise RuntimeError(response.decode(errors="replace"))
    return response


def main():
    fd = open_port()
    try:
        command(fd, "")
        checked(fd, "grep 'upperdir=/mnt/UDISK/overlay/upper' /proc/mounts")
        checked(fd, "mkdir -p /usr/lib/check_tof")
        for source, target in FILES:
            data = source.read_bytes()
            staging = "/tmp/check-tof-install.part"
            checked(fd, ": > " + staging)
            for start in range(0, len(data), 64):
                chunk = data[start:start + 64]
                escaped = "".join(f"\\{value:03o}" for value in chunk)
                command(fd, "printf '" + escaped + "' >> " + staging)
                if start % 16384 == 0:
                    print(f"{target}: {start + len(chunk)}/{len(data)}", flush=True)
            response = checked(fd, "md5sum " + staging)
            if hashlib.md5(data).hexdigest().encode() + b"  " + staging.encode() not in response:
                raise RuntimeError("Transferred file checksum mismatch: " + target)
            checked(fd, "chmod 755 " + staging + " && mv " + staging + " " + target)
            print("Installed and verified:", target, flush=True)
        checked(fd, "sync")
        print("Persistent files installed. Service not started by this installer.", flush=True)
    finally:
        close_port(fd)


if __name__ == "__main__":
    main()
