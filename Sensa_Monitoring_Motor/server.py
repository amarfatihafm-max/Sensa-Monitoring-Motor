"""Backend Sensa: simulasi atau ESP32 USB, pada laptop operator."""
from collections import deque
import argparse
import json
import math
import sqlite3
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

DEVICE = "MTR-01"
SOURCE = "simulation"
STEP_SECONDS = 1
STALE_MS = 3500
WINDOWS = (5, 15, 30)
SCENARIOS = {
    "normal": "Normal",
    "warm": "Peringatan suhu",
    "hot": "Suhu tinggi",
    "vibration": "Getaran tinggi",
    "slow": "RPM rendah",
    "offline": "Putus koneksi",
}
RULES = (
    {"key": "temperature", "name": "Suhu tinggi", "field": "temperature_c",
     "unit": "°C", "direction": "high", "warning": 45, "critical": 55},
    {"key": "vibration", "name": "Getaran tinggi", "field": "vibration_rms",
     "unit": "m/s² RMS", "direction": "high", "warning": 1.4, "critical": 2.2},
    {"key": "speed", "name": "RPM rendah", "field": "rpm",
     "unit": "RPM", "direction": "low", "warning": 1000, "critical": 800},
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY,
    device_id TEXT NOT NULL,
    source TEXT NOT NULL,
    time_ms INTEGER NOT NULL,
    scenario TEXT NOT NULL,
    x REAL, y REAL, z REAL,
    temperature_c REAL, vibration_rms REAL, rpm INTEGER,
    severity TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sample_device_time ON samples(device_id, source, time_ms);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    device_id TEXT NOT NULL,
    source TEXT NOT NULL,
    time_ms INTEGER NOT NULL,
    rule_key TEXT NOT NULL,
    title TEXT NOT NULL,
    severity TEXT NOT NULL,
    value REAL,
    unit TEXT,
    cleared_ms INTEGER,
    acknowledged_ms INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_alarm
ON events(device_id, source, rule_key)
WHERE cleared_ms IS NULL AND severity IN ('warning', 'critical');
"""


def now_ms():
    return time.time_ns() // 1_000_000


def timestamp(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds")


def simulated_values(ms, scenario):
    """Nilai uji sintetis. RMS di sini diberikan oleh simulator sebagai parameter."""
    phase = ms / 1000
    rms = (2.65 if scenario == "vibration" else 0.62) + 0.11 * math.sin(phase / 8)
    base_temperature = {"warm": 49, "hot": 59}.get(scenario, 31)
    return {
        "x": round(rms * math.sin(phase * 2.5), 3),
        "y": round(rms * 0.65 * math.sin(phase * 2.2 + 0.8), 3),
        "z": round(9.81 + rms * 0.55 * math.sin(phase * 2.7), 3),
        "temperature_c": round(base_temperature + 1.3 * math.sin(phase / 48), 2),
        "vibration_rms": round(rms, 3),
        "rpm": round((710 if scenario == "slow" else 1460) + 18 * math.sin(phase / 12)),
    }


def severity_for(rule, value):
    high = rule["direction"] == "high"
    for level in ("critical", "warning"):
        if (high and value >= rule[level]) or (not high and value <= rule[level]):
            return level
    return "normal"


class Monitor:
    source = SOURCE
    rules = RULES
    def __init__(self, path):
        self.lock = threading.Lock()
        self.scenario = "normal"
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        existing = set(row[0] for row in self.db.execute("SELECT DISTINCT source FROM samples"))
        if existing - {self.source}:
            self.db.close()
            raise ValueError("Gunakan database simulasi terpisah dari database live.")
        if not self.db.execute("SELECT id FROM samples LIMIT 1").fetchone():
            current = now_ms()
            with self.db:
                for instant in range(current - 30 * 60_000, current, 4000):
                    self.save_sample(instant, "normal", simulated_values(instant, "normal"))
        self.sample()

    def save_sample(self, ms, scenario, values):
        levels = [severity_for(rule, values[rule["field"]]) if values[rule["field"]] is not None else None for rule in self.rules]
        severity = "critical" if "critical" in levels else "warning" if "warning" in levels else "normal" if "normal" in levels else "unknown"
        self.db.execute(
            """INSERT INTO samples
               (device_id,source,time_ms,scenario,x,y,z,temperature_c,vibration_rms,rpm,severity)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (DEVICE, self.source, ms, scenario, values["x"], values["y"], values["z"],
             values["temperature_c"], values["vibration_rms"], values["rpm"], severity),
        )
        return levels

    def event(self, ms, key, title, severity, value=None, unit=None):
        self.db.execute(
            """INSERT INTO events
               (device_id,source,time_ms,rule_key,title,severity,value,unit)
               VALUES (?,?,?,?,?,?,?,?)""",
            (DEVICE, self.source, ms, key, title, severity, value, unit),
        )

    def acquire(self, ms):
        values = simulated_values(ms, self.scenario)
        levels = self.save_sample(ms, self.scenario, values)
        self.update_alarms(ms, values, levels)

    def update_alarms(self, ms, values, levels):
        active = {row["rule_key"]: row for row in self.db.execute(
            """SELECT id,rule_key,severity FROM events WHERE device_id=? AND source=?
               AND cleared_ms IS NULL AND severity IN ('warning','critical')""",
            (DEVICE, self.source),
        )}
        for rule, severity in zip(self.rules, levels):
            if severity is None:
                continue  # Tidak menyimpulkan alarm pulih dari data hilang.
            key = rule["key"]
            previous = active.get(key)
            if previous and previous["severity"] == severity:
                continue
            if previous:
                self.db.execute("UPDATE events SET cleared_ms=? WHERE id=?", (ms, previous["id"]))
            if severity != "normal":
                self.event(ms, key, rule["name"], severity, values[rule["field"]], rule["unit"])

    def sample(self):
        with self.lock, self.db:
            if self.scenario != "offline":
                self.acquire(now_ms())

    def change(self, scenario):
        with self.lock, self.db:
            previous = self.scenario
            if previous == scenario:
                return
            self.scenario = scenario
            instant = now_ms()
            if scenario == "offline":
                self.event(instant, "offline", "Koneksi simulator diputus", "info")
            elif previous == "offline":
                self.event(instant, "reconnect", "Koneksi simulator pulih", "info")
            if scenario != "offline":
                self.acquire(instant)

    def state(self):
        with self.lock:
            current = now_ms()
            rows = self.db.execute(
                """SELECT * FROM samples WHERE device_id=? AND source=?
                   AND time_ms>=? ORDER BY time_ms,id""",
                (DEVICE, self.source, current - 10_000),
            ).fetchall()
            last = rows[-1] if rows else self.db.execute(
                """SELECT * FROM samples WHERE device_id=? AND source=?
                   ORDER BY time_ms DESC,id DESC LIMIT 1""", (DEVICE, self.source),
            ).fetchone()
            fresh = last is not None and current - last["time_ms"] < STALE_MS
            count = self.db.execute(
                """SELECT COUNT(*) FROM events WHERE device_id=? AND source=?
                   AND cleared_ms IS NULL AND severity IN ('warning','critical')""", (DEVICE, self.source),
            ).fetchone()[0]
            return {
                "device_id": DEVICE, "source": self.source, "server_ms": current,
                "scenario": self.scenario, "scenarios": SCENARIOS,
                "connection": "offline" if self.scenario == "offline" else "online" if fresh else "stale",
                "stale": not fresh, "stale_after_ms": STALE_MS, "sample_interval_ms": STEP_SECONDS * 1000,
                "latest": serialize(last) if last else None,
                "points": [serialize(row) for row in rows], "active_alarms": count,
            }

    def history(self, minutes):
        with self.lock:
            current = now_ms()
            start = current - minutes * 60_000
            rows = self.db.execute(
                """SELECT * FROM samples WHERE device_id=? AND source=?
                   AND time_ms BETWEEN ? AND ? ORDER BY time_ms,id""",
                (DEVICE, self.source, start, current),
            ).fetchall()
            return {"minutes": minutes, "start_ms": start, "end_ms": current,
                    "source": self.source, "points": [serialize(row) for row in rows]}

    def events(self):
        with self.lock:
            rows = self.db.execute(
                """SELECT * FROM events WHERE device_id=? AND source=?
                   ORDER BY (severity IN ('warning','critical') AND cleared_ms IS NULL) DESC, id DESC
                   LIMIT 100""",
                (DEVICE, self.source),
            ).fetchall()
            return {"events": [serialize(row) for row in rows], "rules": self.rules}

    def acknowledge(self, event_id):
        with self.lock, self.db:
            row = self.db.execute("SELECT * FROM events WHERE id=? AND device_id=? AND source=?",
                                  (event_id, DEVICE, self.source)).fetchone()
            if row is None:
                return 404, {"error": "Event tidak ditemukan."}
            if row["acknowledged_ms"] is not None:
                return 200, serialize(row)
            if row["severity"] == "info" or row["cleared_ms"] is not None:
                return 409, {"error": "Hanya alarm aktif yang bisa diakui."}
            self.db.execute("UPDATE events SET acknowledged_ms=? WHERE id=?", (now_ms(), event_id))
            return 200, serialize(self.db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone())


class LiveMonitor(Monitor):
    """Akselerasi asli dalam g dari serial, disimpan dalam m/s².
    Raw points untuk plot 10 detik; snapshot dan RMS sekitar 1 Hz ke SQLite.
    """
    source = "esp32"
    rules = RULES[:2]

    def __init__(self, path, port):
        self.lock = threading.Lock()
        self.scenario = "live"
        self.port = port
        self.connected = False
        self.message = "Menunggu port serial."
        self.diagnostic = ""
        self.acc = deque(maxlen=3000)
        self.temp = None
        self.latest = None
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        existing = set(row[0] for row in self.db.execute("SELECT DISTINCT source FROM samples"))
        if existing - {self.source}:
            self.db.close()
            raise ValueError("Gunakan database live terpisah dari database simulasi.")

    def set_connection(self, connected, message):
        with self.lock, self.db:
            if self.connected != connected:
                self.event(now_ms(), "serial", "Port USB terhubung" if connected else "Port USB terputus", "info")
                self.acc.clear()
                self.temp = None
                self.latest = None
                self.diagnostic = ""
            self.connected = connected
            self.message = message

    def ingest(self, line, ms=None):
        ms = now_ms() if ms is None else ms
        line = line.strip()
        parts = line.split(",")
        with self.lock:
            try:
                if parts[0] == "ACC" and len(parts) == 4:
                    g = [float(v) for v in parts[1:]]
                    if not all(math.isfinite(v) and abs(v) <= 2.1 for v in g):
                        return False
                    x, y, z = [round(v * 9.80665, 5) for v in g]
                    self.acc.append({"time_ms": ms, "x": x, "y": y, "z": z})
                    return True
                if parts[0] == "TEMP" and len(parts) == 2:
                    value = float(parts[1])
                    if not math.isfinite(value) or not -55 <= value <= 125:
                        return False
                    self.temp = (ms, value)
                    return True
                if line.startswith(("!", "DIAG")):
                    self.diagnostic = line[:240]
            except ValueError:
                pass
        return False

    def values(self, ms):
        while self.acc and self.acc[0]["time_ms"] < ms - 10_000:
            self.acc.popleft()
        last = self.acc[-1] if self.acc and ms - self.acc[-1]["time_ms"] < STALE_MS else None
        window = [p for p in self.acc if p["time_ms"] >= ms - 1000]
        rms = None
        # Minimum 10 sampel dan sebaran waktu >= 0,6 detik.
        if last and len(window) >= 10 and window[-1]["time_ms"] - window[0]["time_ms"] >= 600:
            means = [sum(p[k] for p in window) / len(window) for k in ("x","y","z")]
            rms = round(math.sqrt(sum(sum((p[k]-m)**2 for p in window)/len(window)
                                      for k,m in zip(("x","y","z"),means))), 4)
        temp = self.temp[1] if self.temp and ms - self.temp[0] < STALE_MS else None
        return {"x": last["x"] if last else None, "y": last["y"] if last else None,
                "z": last["z"] if last else None, "temperature_c": temp,
                "vibration_rms": rms, "rpm": None}

    def sample(self):
        with self.lock, self.db:
            ms = now_ms()
            values = self.values(ms)
            if not self.connected or (values["x"] is None and values["temperature_c"] is None):
                self.latest = None
                return
            levels = self.save_sample(ms, "live", values)
            self.update_alarms(ms, values, levels)
            severity = "critical" if "critical" in levels else "warning" if "warning" in levels else "normal" if "normal" in levels else "unknown"
            self.latest = dict(values, time_ms=ms, severity=severity)

    def state(self):
        with self.lock:
            ms = now_ms()
            values = self.values(ms)
            fresh = self.connected and (values["x"] is not None or values["temperature_c"] is not None)
            count = self.db.execute(
                "SELECT COUNT(*) FROM events WHERE device_id=? AND source=? AND cleared_ms IS NULL AND severity IN ('warning','critical')",
                (DEVICE, self.source)).fetchone()[0]
            latest = dict(self.latest) if fresh and self.latest else None
            if latest:
                # Status sensor individual tidak boleh menampilkan pembacaan yang stale.
                for field, value in values.items():
                    if value is None:
                        latest[field] = None
            return {"device_id": DEVICE, "source": self.source, "server_ms": ms,
                    "scenario": "live", "scenarios": {}, "port": self.port,
                    "serial_connected": self.connected, "message": self.message,
                    "diagnostic": self.diagnostic, "mpu_online": self.connected and values["x"] is not None,
                    "temp_online": self.connected and values["temperature_c"] is not None,
                    "connection": "online" if fresh else "stale" if self.connected else "offline",
                    "stale": not fresh, "stale_after_ms": STALE_MS, "sample_interval_ms": 1000,
                    "latest": latest, "points": list(self.acc), "active_alarms": count}

    def collect_serial(self, serial, stop):
        while not stop.is_set():
            try:
                with serial.Serial(self.port, 115200, timeout=0.1) as stream:
                    self.set_connection(True, "USB " + self.port + " terbuka.")
                    print("USB terhubung: " + self.port, flush=True)
                    next_sample = time.monotonic() + 1
                    buf = bytearray()
                    while not stop.is_set():
                        data = stream.read(min(4096, max(1, stream.in_waiting)))
                        if data:
                            buf.extend(data)
                            while b"\n" in buf:
                                line, _, rest = buf.partition(b"\n")
                                buf = bytearray(rest)
                                if len(line) <= 512:
                                    self.ingest(line.decode("ascii", errors="replace"))
                            if len(buf) > 512:
                                buf.clear()
                        if time.monotonic() >= next_sample:
                            self.sample()
                            next_sample = time.monotonic() + 1
            except (serial.SerialException, OSError) as error:
                self.set_connection(False, "Gagal membuka/membaca " + self.port + ": " + str(error)[:160])
                print(self.message, flush=True)
                stop.wait(2)


def serialize(row):
    record = dict(row)
    record["timestamp"] = timestamp(record["time_ms"])
    return record


def make_handler(monitor, web):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            pass

        def send_bytes(self, status, content_type, payload):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(payload)

        def reply(self, data, status=200):
            self.send_bytes(status, "application/json; charset=utf-8",
                            json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8"))

        def check_host(self):
            port = self.server.server_port
            if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return True
            self.reply({"error": "Gunakan alamat localhost yang dicetak di terminal."}, 403)
            return False

        def do_GET(self):
            if not self.check_host():
                return
            url = urlsplit(self.path)
            assets = {
                "/": ("index.html", "text/html"),
                "/style.css": ("style.css", "text/css"),
                "/app.js": ("app.js", "text/javascript"),
            }
            if url.path in assets:
                name, kind = assets[url.path]
                self.send_bytes(200, f"{kind}; charset=utf-8", (web / name).read_bytes())
            elif url.path == "/api/status":
                self.reply(monitor.state())
            elif url.path == "/api/events":
                self.reply(monitor.events())
            elif url.path == "/api/history":
                minutes = parse_qs(url.query).get("minutes", ["5"])[0]
                if minutes not in {str(value) for value in WINDOWS}:
                    self.reply({"error": "Pilih rentang 5, 15, atau 30 menit."}, 400)
                else:
                    self.reply(monitor.history(int(minutes)))
            else:
                self.reply({"error": "Halaman tidak ditemukan."}, 404)

        def do_POST(self):
            if not self.check_host():
                return
            host = self.headers["Host"]
            if self.headers.get("Origin") != f"http://{host}":
                self.reply({"error": "Perubahan hanya diterima dari dashboard lokal."}, 403)
                return
            if self.headers.get_content_type() != "application/json":
                self.reply({"error": "Gunakan format JSON."}, 415)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048:
                    raise ValueError()
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError()
            except (ValueError, UnicodeError):
                self.reply({"error": "Isi permintaan tidak valid."}, 400)
                return
            if self.path == "/api/scenario":
                if monitor.source != "simulation":
                    self.reply({"error": "Skenario hanya tersedia pada mode simulasi."}, 409)
                    return
                value = data.get("scenario")
                if not isinstance(value, str) or value not in SCENARIOS:
                    self.reply({"error": "Skenario tidak tersedia."}, 400)
                    return
                monitor.change(value)
                self.reply(monitor.state())
            elif self.path == "/api/acknowledge":
                event_id = data.get("id")
                if type(event_id) is not int or not 1 <= event_id <= 2**63 - 1:
                    self.reply({"error": "ID alarm tidak valid."}, 400)
                    return
                status, result = monitor.acknowledge(event_id)
                self.reply(result, status)
            else:
                self.reply({"error": "Aksi tidak ditemukan."}, 404)

    return Handler


def main():
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--serial", metavar="COM4", help="Mode sensor asli melalui USB serial 115200 baud")
    args = parser.parse_args()
    if args.db is None:
        args.db = root / "data" / ("sensa_live.sqlite3" if args.serial else "sensa.sqlite3")
    if args.serial:
        try:
            import serial
        except ImportError:
            parser.error("Mode USB membutuhkan pyserial: py -3 -m pip install pyserial")
    args.db.parent.mkdir(parents=True, exist_ok=True)
    monitor = LiveMonitor(args.db, args.serial) if args.serial else Monitor(args.db)
    stop = threading.Event()

    def collect():
        while not stop.wait(STEP_SECONDS):
            monitor.sample()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(monitor, root / "web"))
    worker = threading.Thread(target=(lambda: monitor.collect_serial(serial, stop)) if args.serial else collect, name="sensa-collector")
    worker.start()
    print(f"Sensa berjalan di http://127.0.0.1:{server.server_port}/", flush=True)
    print(f"Data {monitor.source} tersimpan di {args.db}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        stop.set()
        worker.join()
        with monitor.lock:
            monitor.db.close()


if __name__ == "__main__":
    main()
