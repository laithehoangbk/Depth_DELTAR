"""Read board diagnostics over the Yuzukilizard UART (run with device access)."""

import array
import fcntl
import os
import select
import termios
import time


PORT = "/dev/ttyACM0"
COMMANDS = [
    "",
    "uname -a",
    "cat /etc/openwrt_release",
    "cat /proc/cmdline",
    "cat /proc/mtd",
    "cat /proc/meminfo",
    "ls /lib/ld-*",
    "ls /sbin",
    "busybox --list",
    "dmesg",
]


# A shared bind-mounted file also coordinates separate Docker device nodes.
UART_LOCK_PATH = os.path.join(os.path.dirname(__file__), "..", "VL53L8CX_TOF", "check_tof", "v851s", "logs", "uart.lock")
_UART_LOCKS = {}


def acquire_uart_lock():
    os.makedirs(os.path.dirname(UART_LOCK_PATH), exist_ok=True)
    lock_fd = os.open(UART_LOCK_PATH, os.O_RDONLY | os.O_CREAT, 0o644)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        os.close(lock_fd)
        raise
    return lock_fd


def release_uart_lock(fd):
    lock_fd = _UART_LOCKS.pop(fd, None)
    if lock_fd is not None:
        os.close(lock_fd)


def open_port():
    lock_fd = acquire_uart_lock()
    try:
        fd = os.open(PORT, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except Exception:
        os.close(lock_fd)
        raise
    try:
        # TIOCEXCL alone can be bypassed by privileged debug containers.
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(fd, termios.TIOCEXCL)
        settings = termios.tcgetattr(fd)
        settings[0] = 0
        settings[1] = 0
        settings[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        settings[3] = 0
        settings[4] = termios.B115200
        settings[5] = termios.B115200
        settings[6][termios.VMIN] = 0
        settings[6][termios.VTIME] = 1
        termios.tcsetattr(fd, termios.TCSANOW, settings)
        fcntl.ioctl(fd, termios.TIOCMBIS, array.array("i", [termios.TIOCM_DTR | termios.TIOCM_RTS]))
    except Exception:
        os.close(fd)
        os.close(lock_fd)
        raise
    _UART_LOCKS[fd] = lock_fd
    return fd


def read_response(fd, timeout=5):
    deadline = time.monotonic() + timeout
    response = b""
    while time.monotonic() < deadline:
        if select.select([fd], [], [], 0.1)[0]:
            try:
                response += os.read(fd, 65536)
            except BlockingIOError:
                continue
            if response.endswith(b"root@TinaLinux:/# "):
                break
    return response


def close_port(fd):
    try:
        fcntl.ioctl(fd, termios.TIOCNXCL)
    finally:
        os.close(fd)
        release_uart_lock(fd)


def main():
    fd = open_port()
    try:
        for command in COMMANDS:
            os.write(fd, (command + "\r").encode())
            response = read_response(fd)
            print(response.decode(errors="replace"), flush=True)
    finally:
        close_port(fd)


if __name__ == "__main__":
    main()
