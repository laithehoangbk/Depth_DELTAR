#!/usr/bin/env python3
"""V851S VL53L8CX serial-to-web bridge; run python3 server.py.
Configuration constants are below. The reader runs on the board, HTTP on the PC.
"""
import collections, fcntl, re, glob, json, os, queue, select, signal, sys, termios, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from wifi import WIFI
from telemetry import TELEMETRY
import camera
from detection import DETECTION
from encoding import ENCODING

HERE = os.path.dirname(os.path.abspath(__file__))
NZ = 64
SERIAL_PORT = os.environ.get("TOF_SERIAL_PORT", "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5B90002943-if00")
DEVICE_ROOT = "/host-dev" if os.path.isdir("/host-dev") else "/dev"
PORT_CONFIG = os.environ.get("TOF_PORT_CONFIG", "/logs/serial-selection.json")
HTTP_HOST = "127.0.0.1"
HTTP_PORT = 8515
LOG_PATH = os.environ.get("TOF_LOG_PATH", "/logs/board.log")
# Keep the shared data API running when only the old viewer is paused.
UI_PAUSE_PATH = os.path.join(os.path.dirname(LOG_PATH), "ui-paused")
SERVICE_RESTART_COMMAND = "/etc/init.d/S99checktof restart"
BAUD = 115200                # Linux console baud
STALE_AFTER = 3.0          # s without frames while the port is open -> "stale"


# --------------------------------------------------------------------------- hub
class Hub:
    """Holds the latest state and fans events out to every connected browser."""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients = set()
        self.status = {"state": "starting", "msg": "Đang khởi động…"}
        self.frame = None
        self.logs = []
        self.samples = collections.deque(maxlen=900)
        self.total_frames = 0
        self.acquisition_gaps = 0
        self.transport_gaps = 0
        self.previous = None

    def _push(self, event, data):
        msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
        for q in list(self.clients):
            try:
                q.put_nowait(msg)
            except queue.Full:          # slow client: drop this message, keep going
                pass

    def set_status(self, state, msg, **extra):
        st = {"state": state, "msg": msg, **extra}
        with self.lock:
            if st == self.status:
                return
            self.status = st
            self._push("status", st)
        print(f"[{time.strftime('%H:%M:%S')}] {state}: {msg}", flush=True)
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  [server] {state}: {msg}\n")
        except OSError:
            pass

    def add_frame(self, n, d, timestamp_us, stream):
        with self.lock:
            now = time.monotonic()
            if self.previous and n > self.previous[0] and timestamp_us > self.previous[1]:
                self.transport_gaps += max(0, n - self.previous[0] - 1)
                # The raw sensor byte counts subframes, not output frames.
                # Report late acquisition intervals from board timestamps instead.
                elapsed_us = timestamp_us - self.previous[1]
                if elapsed_us / (n - self.previous[0]) > 100000:
                    self.acquisition_gaps += 1
            elif self.previous:
                self.samples.clear()
            self.previous = (n, timestamp_us, stream)
            self.samples.append((timestamp_us, now))
            self.total_frames += 1
            self.frame = {"n": n, "d": d, "t_us": timestamp_us, "stream": stream}
            self._push("frame", self.frame)

    def reset_connection(self):
        with self.lock:
            self.frame = None
            self.samples.clear()
            self.previous = None

    def snapshot(self):
        with self.lock:
            acquisition = delivery = 0.0
            if len(self.samples) > 1 and time.monotonic() - self.samples[-1][1] < STALE_AFTER:
                first, last = self.samples[0], self.samples[-1]
                count = len(self.samples) - 1
                acquisition = count * 1e6 / max(1, last[0] - first[0])
                delivery = count / max(0.001, last[1] - first[1])
            return {**self.status, "zones": 64, "configured_hz": 15,
                    "acquisition_hz": round(acquisition, 3), "delivery_hz": round(delivery, 3),
                    "measured_frames": len(self.samples), "total_frames": self.total_frames,
                    "acquisition_gaps": self.acquisition_gaps, "transport_gaps": self.transport_gaps,
                    "frame_age_s": round(time.monotonic() - self.samples[-1][1], 3) if self.samples else None,
                    "frame": self.frame}

    def add_log(self, line):
        with self.lock:
            self.logs = (self.logs + [line])[-200:]
            self._push("log", line)

    def subscribe(self):
        q = queue.Queue(maxsize=200)
        with self.lock:
            self.clients.add(q)
            # bring the new client up to date immediately
            q.put_nowait(f"event: status\ndata: {json.dumps(self.status, ensure_ascii=False)}\n\n".encode())
            for line in self.logs[-50:]:
                q.put_nowait(f"event: log\ndata: {json.dumps(line, ensure_ascii=False)}\n\n".encode())
            if self.frame:
                q.put_nowait(f"event: frame\ndata: {json.dumps(self.frame)}\n\n".encode())
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.clients.discard(q)


HUB = Hub()


# ------------------------------------------------------------------------ serial
def available_ports():
    ports = []
    for path in sorted(glob.glob(os.path.join(DEVICE_ROOT, "ttyACM*"))):
        name = os.path.basename(path)
        if not re.fullmatch(r"ttyACM[0-9]+", name):
            continue
        aliases = [os.path.basename(alias) for alias in
                   glob.glob(os.path.join(DEVICE_ROOT, "serial/by-id/*"))
                   if os.path.realpath(alias) == os.path.realpath(path)]
        ports.append({"port": "/dev/" + name, "path": path,
                      "usb_id": aliases[0] if aliases else ""})
    return ports


def port_candidates(wanted):
    ports = available_ports()
    if wanted:
        return [p["path"] for p in ports if p["port"] == wanted]
    preferred = os.path.realpath(SERIAL_PORT)
    return sorted([p["path"] for p in ports],
                  key=lambda path: (os.path.realpath(path) != preferred, path))


def port_owners(path):
    """Names/PIDs of other processes that have `path` open (helps explain 'busy')."""
    owners = []
    try:
        real = os.path.realpath(path)
        for pid in os.listdir("/proc"):
            if not pid.isdigit() or int(pid) == os.getpid():
                continue
            fd_dir = f"/proc/{pid}/fd"
            try:
                for fd in os.listdir(fd_dir):
                    if os.path.realpath(os.path.join(fd_dir, fd)) == real:
                        with open(f"/proc/{pid}/comm") as f:
                            owners.append(f"{f.read().strip()} (PID {pid})")
                        break
            except (PermissionError, FileNotFoundError, ProcessLookupError):
                pass
    except Exception:
        pass
    return owners


# A shared bind-mounted file also coordinates separate Docker device nodes.
UART_LOCK_PATH = os.path.join(os.path.dirname(LOG_PATH), "uart.lock")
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


def open_serial(path):
    # Match the existing Linux console; do not pulse hardware reset lines.
    lock_fd = acquire_uart_lock()
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except Exception:
        os.close(lock_fd)
        raise
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.ioctl(fd, termios.TIOCEXCL)        # nobody else may open it while we read
        a = termios.tcgetattr(fd)
        a[0] = 0                                  # iflag: raw
        a[1] = 0                                  # oflag: raw
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL   # no HUPCL: don't drop DTR/RTS on close
        a[3] = 0                                  # lflag: raw
        speed = getattr(termios, f"B{BAUD}")
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 0
        # WCH can retain a stale cached line rate after USB reset. Force a
        # line-coding change before selecting the board's configured baud.
        a[4] = a[5] = termios.B9600
        termios.tcsetattr(fd, termios.TCSANOW, a)
        time.sleep(.02)
        a[4] = a[5] = speed
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIFLUSH)
    except Exception:
        os.close(fd)
        os.close(lock_fd)
        raise
    _UART_LOCKS[fd] = lock_fd
    return fd


class SerialWorker(threading.Thread):
    def __init__(self, wanted_port):
        super().__init__(daemon=True)
        self.wanted = wanted_port
        self.fd = None
        self.reset_req = threading.Event()
        self.stop_req = threading.Event()
        self.change_req = threading.Event()
        self.config_lock = threading.Lock()
        self.active_port = None
        self.control_sequence = 0
        self.rx_buffer = b''

    def feed(self, chunk, control=False):
        self.rx_buffer += chunk
        got_frame = False
        while b'\n' in self.rx_buffer:
            raw, self.rx_buffer = self.rx_buffer.split(b'\n', 1)
            line = raw.decode('utf-8', 'replace').strip()
            # A console prompt may precede a complete ToF record.
            position = line.find('F,')
            if position >= 0:
                got_frame = self.handle_line(line[position:]) or got_frame
            elif line and (not control or line.startswith("[")):
                self.handle_line(line)
        if len(self.rx_buffer) > 65536:
            self.rx_buffer = b''
        return got_frame

    def exchange(self, command):
        self.control_sequence += 1
        marker = f'__WEB_CONTROL_{self.control_sequence}__='
        wire = command + "; printf '\\n" + marker + "%s\\n' \"$?\"\r"
        data = bytearray()
        deadline = time.monotonic() + 8
        pattern = re.compile(rb'\r?\n' + marker.encode() + rb'(\d+)\r?\n')

        def receive(timeout):
            if not select.select([self.fd], [], [], timeout)[0]:
                return
            try:
                chunk = os.read(self.fd, 65536)
            except BlockingIOError:
                return
            if not chunk:
                raise OSError('USB disconnected')
            data.extend(chunk)
            self.feed(chunk, control=True)
            if len(data) > 131072:
                raise RuntimeError('Control response too large')

        # Configuration commands can exceed the UART FIFO. Pace them while
        # continuing to parse ToF, and preserve replies arriving during writes.
        encoded = wire.encode()
        for start in range(0, len(encoded), 32):
            pending = memoryview(encoded[start:start + 32])
            while pending:
                if time.monotonic() >= deadline:
                    raise TimeoutError('Board control write timed out')
                try:
                    written = os.write(self.fd, pending)
                    if not written:
                        raise OSError('USB write returned zero')
                    pending = pending[written:]
                except BlockingIOError:
                    receive(.01)
            # select() may return immediately while ToF is arriving. Keep
            # reading for the full pacing interval before the next TX chunk.
            paced_until = time.monotonic() + .008
            while time.monotonic() < paced_until:
                receive(max(0, paced_until - time.monotonic()))
        while time.monotonic() < deadline:
            match = pattern.search(data)
            if match:
                lines = data[:match.start()].decode(errors='replace').replace('\r', '').splitlines()
                if int(match[1]):
                    raise RuntimeError('Board control command failed')
                return '\n'.join(line for line in lines if not line.startswith('F,') and not line.startswith('root@'))
            receive(.1)
        raise TimeoutError('Board control timed out')

    def port_status(self):
        with self.config_lock:
            return {"mode": "manual" if self.wanted else "auto",
                    "selected_port": self.wanted, "active_port": self.active_port,
                    "ports": [{k: v for k, v in p.items() if k != "path"}
                              for p in available_ports()]}

    def select_port(self, wanted):
        if wanted and wanted not in [p["port"] for p in available_ports()]:
            raise ValueError("Cổng không có trong danh sách hiện tại")
        with self.config_lock:
            # Persist only the user's explicit choice, never an automatically found number.
            temporary = PORT_CONFIG + ".tmp"
            with open(temporary, "w", encoding="utf-8") as config:
                json.dump({"port": wanted}, config)
            os.replace(temporary, PORT_CONFIG)
            self.wanted = wanted
            self.change_req.set()
            self.reset_req.clear()

    def handle_line(self, line):
        if line.startswith("F,"):
            p = line.split(",")
            if len(p) == NZ + 4:
                try:
                    n = int(p[1]); d = [int(x) for x in p[2:66]]
                    timestamp_us = int(p[66]); stream = int(p[67])
                    if n < 1 or timestamp_us < 0 or not 0 <= stream < 255 or any(x < 0 or x > 32767 for x in d):
                        return False
                except ValueError:
                    return False
                HUB.add_frame(n, d, timestamp_us, stream)
                return True
            return False
        if re.fullmatch(r"[-0-9,]+", line):   # tail of a frame line cut in half when the port was opened
            return False
        HUB.add_log(line)
        TELEMETRY.record_kernel(line)
        try:                                   # keep a persistent, timestamped copy for diagnosing intermittent faults
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {line}\n")
        except OSError:
            pass
        # one failed attempt right after a reset is normal (sensor was mid-ranging);
        # only report when the firmware keeps failing
        m = re.search(r"Sensor start failed \(attempt (\d+)\)", line)
        if m and int(m.group(1)) >= 3:
            HUB.set_status("sensor", f"Board chạy nhưng không khởi động được cảm biến (lần {m.group(1)}) — "
                                     "kiểm tra dây SDA/SCL/VIN/LPn")
        return False

    def restart_reader(self):
        # Acquisition is a boot service. Restart it without touching the console shell.
        os.write(self.fd, ("\r" + SERVICE_RESTART_COMMAND + "\r").encode())

    def run(self):
        candidate_index = 0
        previous_candidates = None
        while not self.stop_req.is_set():
            with self.config_lock:
                wanted = self.wanted
                if self.change_req.is_set():
                    self.change_req.clear()
                    candidate_index = 0
            candidates = port_candidates(wanted)
            if candidates != previous_candidates:
                candidate_index = 0
                previous_candidates = candidates
            if not candidates:
                HUB.set_status("noport", f"Chờ cổng {wanted}" if wanted else "Không thấy cổng ttyACM — hãy cắm cáp USB")
                time.sleep(0.5)
                continue
            path = candidates[candidate_index % len(candidates)]
            candidate_index += 1
            try:
                self.fd = open_serial(path)
            except OSError as e:
                owners = port_owners(path)
                if owners:
                    HUB.set_status("busy", f"Cổng {path} đang bị chiếm bởi: {', '.join(owners)} — hãy đóng chương trình đó",
                                   owners=owners)
                else:
                    HUB.set_status("busy", f"Không mở được {path}: {e.strerror}")
                time.sleep(1.0)
                continue

            display_port = "/dev/" + os.path.basename(path)
            with self.config_lock:
                self.active_port = display_port
            HUB.reset_connection()
            HUB.set_status("waiting", f"Đã mở {display_port} — chờ dữ liệu từ cảm biến…", port=display_port)
            self.rx_buffer = b''
            last_frame = time.time()
            try:
                while not self.stop_req.is_set():
                    if self.change_req.is_set():
                        break
                    DETECTION.service(self.exchange)
                    ENCODING.service(self.exchange)
                    if WIFI.service(self.exchange):
                        age = HUB.snapshot()["frame_age_s"]
                        if age is not None and age < STALE_AFTER:
                            last_frame = time.time()
                    if TELEMETRY.service(self.exchange):
                        age = HUB.snapshot()["frame_age_s"]
                        if age is not None and age < STALE_AFTER:
                            last_frame = time.time()
                    if self.reset_req.is_set():
                        self.reset_req.clear()
                        HUB.add_log("[server] restart V851S sensor reader")
                        HUB.set_status("waiting", "Đang khởi động lại chương trình đọc…", port=display_port)
                        self.restart_reader()
                        termios.tcflush(self.fd, termios.TCIFLUSH)   # drop frames from before the reset
                        self.rx_buffer = b''
                        last_frame = time.time()
                    r, _, _ = select.select([self.fd], [], [], 0.25)
                    if r:
                        chunk = os.read(self.fd, 4096)
                        if not chunk:                       # hang-up: device went away
                            raise OSError("thiết bị đã ngắt")
                        if self.feed(chunk):
                            last_frame = time.time()
                            HUB.set_status("live", "Đang nhận dữ liệu", port=display_port)
                    if time.time() - last_frame > STALE_AFTER and HUB.status["state"] in ("live", "waiting"):
                        HUB.set_status("stale", "Cổng mở nhưng không có frame — board đang khởi động lại cảm biến?",
                                       port=display_port)
                    if not wanted and time.time() - last_frame > STALE_AFTER:
                        break  # Re-scan, trying the next candidate without sending data to it.
                    if not os.path.exists(path):
                        raise OSError("thiết bị đã bị rút")
            except OSError as e:
                HUB.set_status("lost", f"Mất kết nối USB ({e.strerror or e}) — đang chờ board cắm lại…")
            finally:
                try:
                    fcntl.ioctl(self.fd, termios.TIOCNXCL)
                except OSError:
                    pass
                os.close(self.fd)
                release_uart_lock(self.fd)
                self.fd = None
                with self.config_lock:
                    self.active_port = None
                HUB.reset_connection()
            time.sleep(0.3)


# -------------------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        elif self.path in ("/", "/index.html"):
            if os.path.isfile(UI_PAUSE_PATH):
                self._send(503, ("Giao diện cũ đang tạm dừng. Cầu dữ liệu vẫn chạy. "
                                 "Mở Depth_DELTAR tại http://localhost:8525/.").encode(),
                           "text/plain; charset=utf-8")
                return
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif self.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = HUB.subscribe()
            try:
                self.wfile.write(b"retry: 1000\n\n"); self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=10)
                    except queue.Empty:
                        msg = b": ping\n\n"           # keep-alive, also detects closed tabs
                    self.wfile.write(msg); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                HUB.unsubscribe(q)
        elif self.path == "/api/telemetry":
            self._send(200, json.dumps(TELEMETRY.snapshot(), ensure_ascii=False).encode(), "application/json")
        elif self.path == "/api/status":
            self._send(200, json.dumps(HUB.snapshot(), ensure_ascii=False).encode(), "application/json")
        elif self.path == "/api/ports":
            self._send(200, json.dumps(WORKER.port_status(), ensure_ascii=False).encode(), "application/json")
        elif self.path == "/api/wifi":
            self._send(200, json.dumps(WIFI.snapshot(), ensure_ascii=False).encode(), "application/json")
        elif self.path == '/api/camera':
            state = camera.status(WIFI.snapshot())
            state['control'] = DETECTION.snapshot()
            self._send(200, json.dumps(state, ensure_ascii=False).encode(), 'application/json')
        elif self.path == '/api/camera/encoding':
            self._send(200, json.dumps(ENCODING.snapshot(camera.status(WIFI.snapshot())), ensure_ascii=False).encode(), 'application/json')
        elif self.path == '/vendor/mediamtx-reader.js':
            with open(os.path.join(HERE, 'vendor', 'mediamtx-reader.js'), 'rb') as script:
                self._send(200, script.read(), 'application/javascript')
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if camera.is_whep(self.path):
            camera.proxy(self)
        elif self.path == '/api/camera/encoding':
            try:
                origin = self.headers.get('Origin')
                if origin and origin not in ('http://localhost:8515', 'http://127.0.0.1:8515'):
                    raise ValueError('Nguồn yêu cầu không hợp lệ')
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 2048:
                    raise ValueError('Dữ liệu không hợp lệ')
                payload = json.loads(self.rfile.read(length))
                if WORKER.fd is None:
                    raise ValueError('Cần kết nối USB tới V851S để cấu hình camera')
                camera_state = camera.status(WIFI.snapshot())
                detector_control = DETECTION.snapshot()
                reported_mode = ((camera_state.get('encoder') or {}).get('detection') or {}).get('requested_mode')
                if detector_control['state'] == 'sending' or (detector_control['state'] == 'sent' and reported_mode != detector_control['requested_mode']):
                    raise ValueError('Đang chuyển model, vui lòng chờ')
                ENCODING.submit(payload, camera_state)
                self._send(202, b'{"ok":true}', 'application/json')
            except (ValueError, TypeError) as error:
                self.close_connection = True
                self._send(400, json.dumps({'error': str(error)}, ensure_ascii=False).encode(), 'application/json')
        elif self.path == '/api/camera/detection':
            try:
                origin = self.headers.get('Origin')
                if origin and origin not in ('http://localhost:8515', 'http://127.0.0.1:8515'):
                    raise ValueError('Nguồn yêu cầu không hợp lệ')
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 1024:
                    raise ValueError('Dữ liệu không hợp lệ')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('Dữ liệu không hợp lệ')
                if WORKER.fd is None:
                    raise ValueError('Cần kết nối USB tới V851S để chuyển model')
                if ENCODING.snapshot(camera.status(WIFI.snapshot()))['control']['state'] in ('queued', 'applying', 'waiting'):
                    raise ValueError('Đang đổi cấu hình encoder, vui lòng chờ')
                DETECTION.submit(payload)
                self._send(202, b'{"ok":true}', 'application/json')
            except (ValueError, TypeError) as error:
                self.close_connection = True
                self._send(400, json.dumps({'error': str(error)}, ensure_ascii=False).encode(), 'application/json')
        elif self.path == "/api/wifi":
            try:
                origin = self.headers.get('Origin')
                if origin and origin not in ('http://localhost:8515', 'http://127.0.0.1:8515'):
                    raise ValueError('Nguồn yêu cầu không hợp lệ')
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 2048:
                    raise ValueError('Dữ liệu Wi-Fi không hợp lệ')
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError('Dữ liệu Wi-Fi không hợp lệ')
                if WORKER.fd is None:
                    raise ValueError('Chưa có kết nối USB tới V851S')
                WIFI.submit(payload)
                self._send(202, b'{"ok":true}', 'application/json')
            except (ValueError, TypeError) as error:
                self.close_connection = True
                self._send(400, json.dumps({'error': str(error)}, ensure_ascii=False).encode(), 'application/json')
        elif self.path == "/api/port":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 1024:
                    raise ValueError("Dữ liệu lựa chọn cổng không hợp lệ")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict) or not isinstance(payload.get("port"), (str, type(None))):
                    raise ValueError("Cổng không hợp lệ")
                WORKER.select_port(payload.get("port") or None)
            except (ValueError, TypeError) as error:
                self.close_connection = True
                self._send(400, json.dumps({"error": str(error)}, ensure_ascii=False).encode(), "application/json")
                return
            except OSError as error:
                self._send(500, json.dumps({"error": str(error)}).encode(), "application/json")
                return
            self._send(200, json.dumps(WORKER.port_status()).encode(), "application/json")
        elif self.path == "/api/reset":
            WORKER.reset_req.set()
            self._send(200, b'{"ok":true}', "application/json")
        else:
            self._send(404, b"not found", "text/plain")

    def do_OPTIONS(self):
        if camera.is_whep(self.path):
            camera.proxy(self)
        else:
            self._send(404, b'not found', 'text/plain')

    do_PATCH = do_OPTIONS
    do_DELETE = do_OPTIONS


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    wanted = None
    try:
        with open(PORT_CONFIG, encoding="utf-8") as config:
            wanted = json.load(config).get("port")
        if wanted is not None and (not isinstance(wanted, str) or not re.fullmatch(r"/dev/ttyACM[0-9]+", wanted)):
            wanted = None
    except (OSError, ValueError, AttributeError):
        pass
    WORKER = SerialWorker(wanted)
    WORKER.start()
    CAMERA_MONITOR = threading.Thread(target=camera.monitor, args=(WIFI.snapshot, WORKER.stop_req), daemon=True)
    CAMERA_MONITOR.start()
    try:
        srv = Server((HTTP_HOST, HTTP_PORT), Handler)
    except OSError as error:
        sys.exit(f"Không mở được HTTP {HTTP_PORT}: {error}")
    print(f"Mở trình duyệt: http://localhost:{HTTP_PORT}", flush=True)
    def stop_server(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_server)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("Đã dừng web server.")
    finally:
        WORKER.stop_req.set()
        WORKER.join(timeout=5)
        CAMERA_MONITOR.join(timeout=3)
        srv.server_close()
