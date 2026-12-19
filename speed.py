"""DRIVEGUARD AI - vehicle speed from a demo control or a real OBD-II adapter."""
import threading
import time

import config as C


class SpeedMonitor:
    def __init__(self):
        self.mode = C.SPEED_MODE if C.SPEED_MODE in ("demo", "obd") else "demo"
        self.demo_speed = 0.0
        self.obd_speed = None
        self.obd_status = "Not connected"
        self._obd_stop = threading.Event()
        self._over_since = None
        if self.mode == "obd":
            self._start_obd()

    # ---------- choosing the source ----------
    def set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        self._over_since = None
        if mode == "obd":
            self._start_obd()
        else:
            self._obd_stop.set()
            self.obd_speed = None
            self.obd_status = "Not connected"

    def demo_change(self, delta):
        self.demo_set(self.demo_speed + delta)

    def demo_set(self, value):
        self.demo_speed = float(max(0, min(round(value), C.SPEED_LIMIT_KMH * 1.5)))

    # ---------- reading the speed ----------
    def value(self):
        return self.demo_speed if self.mode == "demo" else self.obd_speed

    def source_label(self):
        return "DEMO (simulated)" if self.mode == "demo" else self.obd_status

    def evaluate(self):
        """Returns the current speed, its zone, and whether the overspeed alarm is active."""
        speed = self.value()
        now = time.time()
        if speed is None:
            zone = "NO DATA"
        elif speed < 1:
            zone = "STOPPED"
        elif speed < C.SPEED_LOW_KMH:
            zone = "LOW"
        elif speed < C.SPEED_LIMIT_KMH * C.SPEED_HIGH_FRACTION:
            zone = "NORMAL"
        elif speed <= C.SPEED_LIMIT_KMH:
            zone = "HIGH"
        else:
            zone = "OVERSPEED"

        if zone == "OVERSPEED":
            if self._over_since is None:
                self._over_since = now
        else:
            self._over_since = None
        over_secs = now - self._over_since if self._over_since is not None else 0.0
        return dict(speed=speed, zone=zone, over_secs=over_secs,
                    overspeed=over_secs >= C.SPEED_ALERT_SECONDS)

    def close(self):
        self._obd_stop.set()

    # ---------- OBD-II (runs in its own thread) ----------
    def _start_obd(self):
        self._obd_stop = threading.Event()
        self.obd_speed = None
        threading.Thread(target=self._obd_worker, args=(self._obd_stop,), daemon=True).start()

    def _obd_worker(self, stop):
        try:
            import obd
        except ImportError:
            self.obd_status = "python-obd not installed"
            return

        self.obd_status = "Connecting to OBD-II…"
        connection = None
        try:
            connection = obd.OBD(C.OBD_PORT)          # None = find the adapter automatically
            if stop.is_set():
                return
            if not connection.is_connected():
                self.obd_status = "OBD-II adapter not found"
                return
            self.obd_status = "OBD-II connected"
            while not stop.is_set():
                response = connection.query(obd.commands.SPEED)
                if response.is_null():
                    self.obd_speed = None
                else:
                    self.obd_speed = float(response.value.magnitude)   # km/h
                stop.wait(0.5)
        except Exception as error:
            self.obd_status = "OBD-II error"
            print("OBD-II error:", error)
        finally:
            self.obd_speed = None
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass