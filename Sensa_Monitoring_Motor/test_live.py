"""Uji tanpa perangkat: masukan serial tiruan hanya digunakan dalam tes."""
import json
import math
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer
from server import Monitor, LiveMonitor, now_ms, make_handler

class TestSensa(unittest.TestCase):
    def test_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.sqlite3"
            m = LiveMonitor(path, "COM4")
            self.assertEqual(m.state()["connection"], "offline")
            self.assertEqual(m.history(5)["points"], [])
            m.set_connection(True, "USB ready")
            self.assertEqual(m.state()["connection"], "stale")
            t = now_ms()
            for i in range(24):
                self.assertTrue(m.ingest(f"ACC,{(-1)**i * .1},0,1", t - 950 + 40*i))
            for line in ("ACC,nan,0,1", "ACC,3,0,1", "TEMP,-127", "TEMP,nan", "! DS18B20 belum terbaca"):
                self.assertFalse(m.ingest(line))
            m.sample()
            s = m.state()
            self.assertEqual(s["source"], "esp32")
            self.assertEqual(s["connection"], "online")
            self.assertTrue(s["mpu_online"])
            self.assertFalse(s["temp_online"])
            self.assertIsNone(s["latest"]["temperature_c"])
            self.assertIsNone(s["latest"]["rpm"])
            self.assertAlmostEqual(s["latest"]["vibration_rms"], .980665, places=3)
            self.assertEqual(len(s["points"]), 24)
            self.assertTrue(m.ingest("TEMP,57.25"))
            m.sample()
            self.assertTrue(m.state()["temp_online"])
            self.assertEqual(m.state()["latest"]["temperature_c"], 57.25)
            alarms = [e for e in m.events()["events"] if e["severity"] == "critical"]
            self.assertEqual(len(alarms), 1)
            self.assertEqual(m.acknowledge(alarms[0]["id"])[0], 200)
            self.assertTrue(m.ingest("TEMP,25"))
            m.sample()
            self.assertEqual(m.state()["active_alarms"], 0)
            m.set_connection(False, "USB gone")
            m.sample()
            self.assertIsNone(m.state()["latest"])
            self.assertEqual(m.state()["points"], [])
            self.assertEqual(len(m.history(5)["points"]), 3)
            m.db.close()
            m = LiveMonitor(path, "COM4")
            self.assertEqual(len(m.history(5)["points"]), 3)
            self.assertIsNone(m.state()["latest"])
            m.db.close()

    def test_simulation(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = Monitor(Path(tmp) / "sim.sqlite3")
            self.assertEqual(m.state()["source"], "simulation")
            self.assertGreater(len(m.history(30)["points"]), 400)
            m.change("hot")
            self.assertEqual(m.state()["latest"]["severity"], "critical")
            m.change("offline")
            self.assertEqual(m.state()["connection"], "offline")
            m.db.close()

    def test_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = LiveMonitor(Path(tmp)/"live.db", "COM4")
            srv = ThreadingHTTPServer(("127.0.0.1",0), make_handler(m, Path(__file__).parent/"web"))
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{srv.server_port}"
            try:
                for route in ("/","/style.css","/app.js","/api/status","/api/events","/api/history?minutes=5"):
                    with urllib.request.urlopen(url+route) as res:
                        self.assertEqual(res.status,200)
                req=urllib.request.Request(url+"/api/scenario", b'{"scenario":"hot"}',
                    {"Origin":url,"Content-Type":"application/json"})
                with self.assertRaises(urllib.error.HTTPError) as err:
                    urllib.request.urlopen(req)
                self.assertEqual(err.exception.code,409)
            finally:
                srv.shutdown();srv.server_close();thread.join();m.db.close()

if __name__ == "__main__":
    unittest.main()
