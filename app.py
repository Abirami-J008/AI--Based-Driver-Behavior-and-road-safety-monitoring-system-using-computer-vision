"""DRIVEGUARD AI - dashboard with vehicle speed (demo + OBD-II) and overspeed alerts."""
import queue
import time
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageTk

import config as C
import ui_theme as T
from audio import AudioManager
from engine import DetectionEngine
from speed import SpeedMonitor

ctk.set_appearance_mode("dark")

PAGES = [
    ("dashboard", "Dashboard", "dashboard"),
    ("analytics", "Driver Analytics", "chart"),
    ("alerts", "Safety Alerts", "bell"),
    ("settings", "Detection Settings", "gear"),
    ("about", "About System", "info"),
]

# Alerts in priority order (most urgent first)
ALERTS = {
    "drowsiness": dict(title="DROWSINESS", icon="eye", color=T.RED, level="CRITICAL", sound="drowsiness"),
    "overspeed": dict(title="OVERSPEED", icon="speed", color=T.ORANGE_DEEP, level="HIGH PRIORITY", sound="overspeed"),
    "phone": dict(title="PHONE USAGE", icon="phone", color=T.ORANGE_DEEP, level="HIGH PRIORITY", sound="phone"),
    "head": dict(title="HEAD DISTRACTION", icon="head", color=T.ORANGE, level="WARNING", sound="distraction"),
    "gaze": dict(title="EYES OFF ROAD", icon="gaze", color=T.YELLOW, level="WARNING", sound="gaze"),
    "yawn": dict(title="YAWNING", icon="mouth", color=T.AMBER, level="ATTENTION REQUIRED", sound="yawn"),
}
ORDER = list(ALERTS)

ZONE_COLORS = {"NO DATA": T.IDLE_GREY, "STOPPED": T.SOFT_BLUE, "LOW": T.SOFT_BLUE,
               "NORMAL": T.GREEN, "HIGH": T.YELLOW, "OVERSPEED": T.ORANGE_DEEP}

# (card key, alert name, icon, title, planned?)
MODULES = [
    ("drowsiness", "drowsiness", "eye", "DROWSY", False),
    ("head", "head", "head", "HEAD", False),
    ("gaze", "gaze", "gaze", "GAZE", False),
    ("yawn", "yawn", "mouth", "YAWN", False),
    ("phone", "phone", "phone", "PHONE", False),
    ("session", None, "chart", "SESSION", False),
    ("drinking", None, "cup", "DRINK", True),
    ("smoking", None, "cigarette", "SMOKE", True),
    ("belt", None, "belt", "BELT", True),
]


def compute_layout(w, h):
    """Works out where every panel goes for the current window size."""
    m, gap = 16, 10
    header = (m, m, w - m, m + 56)
    top = header[3] + gap
    footer = (m, h - m - 68, w - m, h - m)
    bottom = footer[1] - gap

    side_w = 190 if w >= 1150 else 64
    sidebar = (m, top, m + side_w, bottom)
    cx0, cx1 = sidebar[2] + gap, w - m
    cam_w = int((cx1 - cx0) * 0.62)
    camera = (cx0, top, cx0 + cam_w, bottom)          # tall camera panel

    rx0 = camera[2] + gap
    hero = (rx0, top, cx1, top + 52)
    speed = (rx0, hero[3] + gap, cx1, hero[3] + gap + 80)
    alert_h = 156 if bottom - top >= 470 else 140
    alerts = (rx0, speed[3] + gap, cx1, speed[3] + gap + alert_h)

    tile_gap = 8
    grid_top = alerts[3] + gap
    tile_h = (bottom - grid_top - 2 * tile_gap) / 3
    tile_w = (cx1 - rx0 - 2 * tile_gap) / 3
    modules = []
    for r in range(3):
        for c in range(3):
            x0 = rx0 + c * (tile_w + tile_gap)
            y0 = grid_top + r * (tile_h + tile_gap)
            modules.append((int(x0), int(y0), int(x0 + tile_w), int(y0 + tile_h)))
    return dict(header=header, footer=footer, sidebar=sidebar, camera=camera, hero=hero,
                speed=speed, alerts=alerts, modules=modules)


def round_rect(cv, x0, y0, x1, y1, r, **kw):
    """Rounded rectangle / pill on a canvas."""
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(pts, smooth=True, **kw)


def fit(s, n):
    return s if len(s) <= n else s[:n - 1] + "…"


def short_dir(d, fwd="Forward"):
    if not d:
        return "—"
    word = d.split()[-1].capitalize()
    return fwd if word == "Forward" else word


class DriveGuardApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        # Keep CustomTkinter's own DPI scaling out of the way so our pixel layout stays exact
        try:
            s = self._get_window_scaling()
            if abs(s - 1.0) > 0.01:
                ctk.set_widget_scaling(1.0 / s)
                ctk.set_window_scaling(1.0 / s)
        except Exception:
            pass

        self.title("DRIVEGUARD AI")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1280, sw - 40), min(720, sh - 90)
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{max((sh - h) // 2 - 20, 0)}")
        self.minsize(1000, 620)
        self.configure(fg_color=T.NAVY)

        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg=T.NAVY)
        self.canvas.pack(fill="both", expand=True)

        self.engine = DetectionEngine()
        self.audio = AudioManager()
        self.speed = SpeedMonitor()
        self.sp = self.speed.evaluate()
        self.speed_boxes = []
        self.speed_bar = (0, 1, 0, 1)
        self.engine_state = "idle"      # idle / starting / running / stopping / error
        self.error_text = ""
        self.calibrated = False
        self.monitor_start = None
        self.banner = ("", T.GREEN)
        self.banner_until = 0.0
        self.last = None                # newest result from the engine
        self.chip_key = None
        self.video_id = None
        self.video_photo = None
        self.active = {}                # active alerts: name -> start time
        self.events_log = []            # newest first
        self.session_alerts = 0
        self.live = {}                  # canvas items updated every frame

        self.L = None
        self.chrome = None
        self.bg_photo = None
        self.last_size = (0, 0)
        self.icon_cache = {}
        self.nav_boxes = []
        self.active_page = "dashboard"
        self.note = ""
        self.note_job = None
        self.resize_job = None
        self.clock_job = None
        self.poll_job = None
        self.clock_id = None
        self.date_id = None
        self.buttons = {}
        self.button_windows = {}

        self.build_buttons()
        self.canvas.bind("<Configure>", self.on_resize)
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        for key in ("c", "C"):
            self.bind(f"<KeyPress-{key}>", lambda e: self.calibrate())
        for key in ("m", "M"):
            self.bind(f"<KeyPress-{key}>", lambda e: self.toggle_mute())
        self.bind("<Up>", lambda e: self.speed_key(C.DEMO_STEP_KMH))
        self.bind("<Down>", lambda e: self.speed_key(-C.DEMO_STEP_KMH))
        self.bind("<Prior>", lambda e: self.speed_key(20))
        self.bind("<Next>", lambda e: self.speed_key(-20))
        self.protocol("WM_DELETE_WINDOW", self.on_exit)
        self.tick_clock()
        self.poll_engine()
        self.after(2500, self.draw_ui)   # refresh the Audio status once the voice has loaded

    # ------------------------------------------------------------ small helpers
    def text(self, x, y, s, size=13, color=T.WHITE, font=T.FONT_UI, anchor="w", bold=False, width=0):
        fnt = (font, -size, "bold") if bold else (font, -size)
        return self.canvas.create_text(x, y, text=s, fill=color, font=fnt, anchor=anchor,
                                       width=width, justify="center" if anchor == "center" else "left",
                                       tags="ui")

    def icon(self, name, x, y, size=24, color=T.CYAN):
        key = (name, size, color)
        if key not in self.icon_cache:
            self.icon_cache[key] = ImageTk.PhotoImage(T.make_icon(name, size, color))
        return self.canvas.create_image(x, y, image=self.icon_cache[key], anchor="center", tags="ui")

    def pill(self, x, cy, s, color, align="left"):
        """A small rounded status label with a coloured dot. Returns its width."""
        w = len(s) * 7 + 34
        left = x if align == "left" else x - w
        round_rect(self.canvas, left, cy - 13, left + w, cy + 13, 13,
                   fill=T.mix(color, T.PANEL, 0.20), outline=T.mix(color, T.PANEL, 0.55), tags="ui")
        self.canvas.create_oval(left + 11, cy - 4, left + 19, cy + 4, fill=color, width=0, tags="ui")
        self.text(left + 26, cy, s, 11, color)
        return w

    def camera_inner(self):
        """The area inside the camera panel where the video picture goes."""
        x0, y0, x1, y1 = self.L["camera"]
        return x0 + 22, y0 + 44, x1 - 22, y1 - 48

    @staticmethod
    def speed_text(sp):
        return f"{sp['speed']:.0f}" if sp["speed"] is not None else "—"

    # ------------------------------------------------------------ alerts logic
    def alert_names(self, r, sp):
        names = []
        if r and r["drowsy"]:
            names.append("drowsiness")
        if sp["overspeed"]:
            names.append("overspeed")
        if r and r["phone_alert"]:
            names.append("phone")
        if r and r["distracted"]:
            names.append("head")
        if r and r["gaze_distracted"]:
            names.append("gaze")
        if r and r["yawning"]:
            names.append("yawn")
        return sorted(names, key=ORDER.index)

    def alert_detail(self, name, r):
        if name == "overspeed":
            return f"{self.speed_text(self.sp)} km/h  ·  limit {C.SPEED_LIMIT_KMH:.0f} km/h"
        if r is None:
            return ""
        if name == "drowsiness":
            return f"Eyes closed for {r['closed_secs']:.1f} s"
        if name == "phone":
            conf = f"  ·  {r['phone_conf'] * 100:.0f}%" if r["phone_conf"] else ""
            return f"Phone visible for {r['phone_secs']:.1f} s{conf}"
        if name == "head":
            return f"{r['head_dir']} for {r['away_secs']:.1f} s"
        if name == "gaze":
            return f"{r['gaze_dir']} for {r['gaze_secs']:.1f} s"
        if name == "yawn":
            return f"Yawn count: {r['yawn_count']}"
        return ""

    def spoken_message(self, name, r):
        if name == "overspeed":
            return C.OVERSPEED_VOICE.format(speed=self.speed_text(self.sp), limit=f"{C.SPEED_LIMIT_KMH:.0f}")
        if name == "head":
            phrase = C.HEAD_PHRASES.get(r["head_dir"], "looking away")
            return f"Distraction detected. You are {phrase}. Please face the road."
        if name == "gaze":
            phrase = C.GAZE_PHRASES.get(r["gaze_dir"], "away")
            return f"Your eyes are off the road, looking {phrase}. Please look ahead."
        return C.VOICE_MESSAGES[name]

    def top_active(self):
        return next((n for n in ORDER if n in self.active), None)

    def update_alert_log(self, names):
        """Records when alerts start and end. Returns True if the set of active alerts changed."""
        now = time.time()
        previous = set(self.active)
        for name in names:
            if name not in self.active:
                self.active[name] = now
                self.session_alerts += 1
                self.events_log.insert(0, dict(time=time.strftime("%H:%M:%S"), name=name,
                                               start=now, duration=None))
                del self.events_log[20:]
        for name in previous - set(names):
            start = self.active.pop(name)
            for ev in self.events_log:
                if ev["name"] == name and ev["start"] == start:
                    ev["duration"] = now - start
                    break
        return set(names) != previous

    def hero_status(self):
        top = self.top_active()
        if top:
            a = ALERTS[top]
            return a["level"], a["color"], a["title"].title()
        state = self.engine_state
        if state != "running":
            table = {"idle": ("NOT STARTED", T.WHITE, "Press START to begin"),
                     "starting": ("STARTING…", T.AQUA, "Loading the AI models"),
                     "stopping": ("STOPPING…", T.AQUA, "Closing the camera"),
                     "error": ("CAMERA PROBLEM", T.WHITE, fit(self.error_text, 28))}
            return table[state]
        if self.last is None:
            return "MONITORING ACTIVE", T.GREEN, "Waiting for the first frame"
        if not self.last["face"]:
            return "ATTENTION REQUIRED", T.AMBER, "Driver face not visible"
        return "SAFE", T.GREEN, "Normal driving behaviour"

    def module_values(self, key, r):
        """The two live texts for a detection card: (main value, small line)."""
        if key == "session":
            alerts = f"{self.session_alerts} alerts"
            if self.monitor_start is None:
                return "—", alerts
            minutes, seconds = divmod(int(time.time() - self.monitor_start), 60)
            return f"{minutes:02d}:{seconds:02d}", alerts
        if r is None:
            return "—", ""
        if key == "phone":
            main = f"{r['phone_conf'] * 100:.0f}%" if r["phone_conf"] else "None"
            return main, f"Visible {r['phone_secs']:.1f}s"
        if not r["face"]:
            return "—", "No face"
        if key == "drowsiness":
            return f"{r['ear']:.2f}", f"EAR · closed {r['closed_secs']:.1f}s"
        if key == "head":
            return short_dir(r["head_dir"], "Ahead"), f"Away {r['away_secs']:.1f}s"
        if key == "gaze":
            return short_dir(r["gaze_dir"], "Ahead"), f"x {r['gaze_x']:.2f} · y {r['gaze_y']:.2f}"
        if key == "yawn":
            return f"{r['mar']:.2f}", f"MAR · count {r['yawn_count']}"
        return "—", ""

    # ------------------------------------------------------------ buttons and controls
    def build_buttons(self):
        font = ctk.CTkFont(family=T.FONT_UI_BOLD, size=14)
        commands = {
            "start": self.start_monitoring,
            "stop": self.stop_monitoring,
            "calibrate": self.calibrate,
            "mute": self.toggle_mute,
            "exit": self.on_exit,
        }
        specs = [
            ("start", "▶  START", 150, T.CYAN, T.AQUA, "#06233F"),
            ("stop", "■  STOP", 120, "#2A6496", "#3A7AB0", T.WHITE),
            ("calibrate", "◎  CALIBRATE", 150, "#2A6496", "#3A7AB0", T.WHITE),
            ("mute", "MUTE", 100, "#2A6496", "#3A7AB0", T.WHITE),
            ("exit", "EXIT", 90, "#1B4E7C", "#2A6496", T.WHITE),
        ]
        for key, label, width, fg, hover, txt in specs:
            btn = ctk.CTkButton(self.canvas, text=label, width=width, height=40, corner_radius=12,
                                fg_color=fg, hover_color=hover, text_color=txt, font=font,
                                command=commands[key], bg_color=T.PANEL)
            self.buttons[key] = (btn, width)

    def place_buttons(self):
        x0, y0, x1, y1 = self.L["footer"]
        cy = (y0 + y1) // 2
        x = x0 + 16
        for key, (btn, width) in self.buttons.items():
            if key in self.button_windows:
                self.canvas.coords(self.button_windows[key], x, cy)
            else:
                self.button_windows[key] = self.canvas.create_window(x, cy, window=btn, anchor="w")
            try:
                r, g, b = self.chrome.getpixel((x + 4, cy - 17))
                btn.configure(bg_color="#%02x%02x%02x" % (r, g, b))
            except Exception:
                pass
            x += width + 10

    def start_monitoring(self):
        if self.engine.is_running():
            self.set_note("Monitoring is already running." if self.engine_state == "running"
                          else "Please wait a moment...")
            return
        self.error_text = ""
        self.calibrated = False
        self.engine_state = "starting"
        self.engine.start()
        self.draw_ui()

    def stop_monitoring(self):
        if not self.engine.is_running():
            self.set_note("Monitoring is not running.")
            return
        self.engine_state = "stopping"
        self.engine.stop()
        self.draw_ui()

    def calibrate(self):
        if self.engine_state != "running":
            self.set_note("Start monitoring first, then calibrate while looking at the road.")
            return
        self.engine.calibrate()

    def toggle_mute(self):
        muted = self.audio.toggle_mute()
        self.buttons["mute"][0].configure(text="UNMUTE" if muted else "MUTE")
        self.set_note("Sound muted." if muted else "Sound on.")

    def speed_key(self, delta):
        if self.speed.mode == "demo":
            self.speed.demo_change(delta)

    def speed_action(self, action, x):
        if action == "mode_demo":
            self.speed.set_mode("demo")
            self.set_note("Demo speed: use the bar, − / + or the arrow keys.")
        elif action == "mode_obd":
            self.speed.set_mode("obd")
            self.set_note("OBD-II: connecting to the adapter… (see the status next to VEHICLE SPEED)")
        else:
            if self.speed.mode != "demo":
                self.set_note("Switch to DEMO to set the speed by hand.")
                return
            if action == "demo_minus":
                self.speed.demo_change(-C.DEMO_STEP_KMH)
            elif action == "demo_plus":
                self.speed.demo_change(C.DEMO_STEP_KMH)
            elif action == "bar":
                bx0, bx1, by, scale = self.speed_bar
                self.speed.demo_set((x - bx0) / (bx1 - bx0) * scale)

    def set_note(self, message):
        if self.L is None:
            return
        self.note = message
        self.draw_ui()
        if self.note_job:
            self.after_cancel(self.note_job)
        self.note_job = self.after(3500, self.clear_note)

    def clear_note(self):
        self.note = ""
        self.note_job = None
        self.draw_ui()

    def on_click(self, event):
        for x0, y0, x1, y1, page, label in self.nav_boxes:
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                self.active_page = page
                if page == "dashboard":
                    self.draw_ui()
                else:
                    self.set_note(f"{label} page is added in a later stage")
                return
        for x0, y0, x1, y1, action in self.speed_boxes:
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                self.speed_action(action, event.x)
                return

    def on_drag(self, event):
        for x0, y0, x1, y1, action in self.speed_boxes:
            if action == "bar" and x0 <= event.x <= x1 and y0 <= event.y <= y1:
                self.speed_action("bar", event.x)

    def tick_clock(self):
        try:
            if self.clock_id:
                self.canvas.itemconfigure(self.clock_id, text=time.strftime("%H:%M:%S"))
            if self.date_id:
                self.canvas.itemconfigure(self.date_id, text=time.strftime("%a, %d %b %Y"))
        except tk.TclError:
            pass
        self.clock_job = self.after(1000, self.tick_clock)

    def on_exit(self):
        self.engine.stop(wait=True)
        self.speed.close()
        self.audio.close()
        for job in (self.resize_job, self.note_job, self.clock_job, self.poll_job):
            if job:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
        self.destroy()

    # ------------------------------------------------------------ reading the engine
    def poll_engine(self):
        """Runs about 30 times a second: picks up messages, the newest picture, and checks alerts."""
        try:
            self.handle_events()
            self.handle_frame()
            self.refresh()
        except Exception as error:
            print("Dashboard update error:", error)
        self.poll_job = self.after(30, self.poll_engine)

    def handle_events(self):
        while True:
            try:
                kind, value, message = self.engine.events.get_nowait()
            except queue.Empty:
                return
            if kind == "state":
                if value == "error":
                    self.engine_state = "error"
                    self.error_text = message
                elif value == "stopped":
                    self.engine_state = "idle"
                else:
                    self.engine_state = value          # starting / running
                    self.error_text = ""
                if value == "running":
                    self.monitor_start = time.time()
                if value in ("error", "stopped"):
                    self.monitor_start = None
                    self.last = None
                    self.chip_key = None
                    self.clear_video()
                self.set_note(message)
            elif kind == "calibrated":
                if value:
                    self.calibrated = True
                    self.banner = ("CALIBRATED ✓  Straight-ahead position saved", T.GREEN)
                else:
                    self.banner = ("CALIBRATION FAILED  No face found", T.AMBER)
                self.banner_until = time.time() + 3.0
                self.set_note(message)

    def handle_frame(self):
        try:
            r = self.engine.frames.get_nowait()
        except queue.Empty:
            return
        if self.engine_state != "running":
            return
        self.last = r
        self.show_frame(r)

    def refresh(self):
        """Checks every alert (camera + speed), updates the screen, and plays beep + voice."""
        self.sp = self.speed.evaluate()
        r = self.last if self.engine_state == "running" else None
        names = self.alert_names(r, self.sp)
        changed = self.update_alert_log(names)
        key = (r["face"], r["head_dir"], r["gaze_dir"], int(r["fps"])) if r else None
        if changed or key != self.chip_key:       # redraw only when something structural changes
            self.chip_key = key
            self.draw_ui()
        self.update_live(r)
        if names:                                  # beep + voice for the most urgent alert
            top = names[0]
            self.audio.alert(ALERTS[top]["sound"], self.spoken_message(top, r))

    def update_live(self, r):
        """Updates numbers, durations and the speed gauge every frame without redrawing everything."""
        cv = self.canvas
        sp = self.sp
        try:
            for key, alert, icon_name, title, planned in MODULES:
                if not planned and f"{key}_main" in self.live:
                    main, sub = self.module_values(key, r)
                    cv.itemconfigure(self.live[f"{key}_main"], text=main)
                    cv.itemconfigure(self.live[f"{key}_sub"], text=sub)
            for name in self.active:
                if f"row_{name}" in self.live:
                    cv.itemconfigure(self.live[f"row_{name}"], text=self.alert_detail(name, r))
            top = self.top_active()
            if top and "banner" in self.live:
                cv.itemconfigure(self.live["banner"], text=self.alert_detail(top, r))
            if "speed_num" in self.live:
                cv.itemconfigure(self.live["speed_num"], text=self.speed_text(sp),
                                 fill=T.ORANGE_DEEP if sp["zone"] == "OVERSPEED" else T.WHITE)
                cv.itemconfigure(self.live["speed_zone"], text=sp["zone"], fill=ZONE_COLORS[sp["zone"]])
                cv.itemconfigure(self.live["speed_src"], text=fit(self.speed.source_label(), 24))
                self.place_marker(sp["speed"])
        except tk.TclError:
            pass

    def place_marker(self, speed):
        marker = self.live.get("speed_marker")
        if marker is None:
            return
        bx0, bx1, by, scale = self.speed_bar
        if speed is None:
            self.canvas.itemconfigure(marker, state="hidden")
            return
        mx = bx0 + (bx1 - bx0) * min(max(speed, 0), scale) / scale
        self.canvas.coords(marker, mx - 5, by - 15, mx + 5, by - 15, mx, by - 6)
        self.canvas.itemconfigure(marker, state="normal")

    def show_frame(self, r):
        photo = ImageTk.PhotoImage(Image.fromarray(r["image"]))
        ix0, iy0, ix1, iy1 = self.camera_inner()
        cx, cy = (ix0 + ix1) // 2, (iy0 + iy1) // 2
        if self.video_id is None:
            self.video_id = self.canvas.create_image(cx, cy, image=photo, anchor="center", tags="video")
            self.canvas.tag_raise("video", "chrome")
            self.canvas.tag_lower("video", "ui")
        else:
            self.canvas.itemconfigure(self.video_id, image=photo)
            self.canvas.coords(self.video_id, cx, cy)
        self.video_photo = photo           # keep a reference, or the picture disappears

    def clear_video(self):
        if self.video_id is not None:
            self.canvas.delete(self.video_id)
        self.video_id = None
        self.video_photo = None

    # ------------------------------------------------------------ drawing
    def on_resize(self, event):
        if self.chrome is None:
            self.redraw()
            return
        if (event.width, event.height) == self.last_size:
            return
        if self.resize_job:
            self.after_cancel(self.resize_job)
        self.resize_job = self.after(120, self.redraw)

    def card_specs(self):
        L = self.L
        specs = []

        def add(box, radius=18, a_top=0.14, a_bot=0.06, border=T.SOFT_BLUE, border_alpha=0.30,
                tint=(255, 255, 255)):
            specs.append(dict(box=tuple(int(v) for v in box), radius=radius, a_top=a_top,
                              a_bot=a_bot, border=border, border_alpha=border_alpha, tint=tint))

        add(L["header"], 16, 0.18, 0.09)
        add(L["sidebar"])
        add(L["camera"], 20, 0.50, 0.62, T.CYAN, 0.70, tint=(4, 16, 34))
        add(L["hero"], 16, 0.16, 0.07, T.CYAN, 0.40)
        add(L["speed"], 16)
        add(L["alerts"])
        for box in L["modules"]:
            add(box, 14)
        add(L["footer"], 16, 0.18, 0.09)
        return specs

    def redraw(self):
        self.resize_job = None
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w < 400 or h < 300:
            return
        self.last_size = (w, h)
        self.L = compute_layout(w, h)

        camera = tuple(int(v) for v in self.L["camera"])
        self.chrome = T.render_chrome((w, h), self.card_specs(), [(camera, 20, T.CYAN)])
        self.bg_photo = ImageTk.PhotoImage(self.chrome)

        self.canvas.delete("chrome")
        self.canvas.create_image(0, 0, image=self.bg_photo, anchor="nw", tags="chrome")
        self.canvas.tag_lower("chrome")

        self.draw_ui()
        self.place_buttons()

        # tell the engine how big the camera picture should be, and re-centre it
        ix0, iy0, ix1, iy1 = self.camera_inner()
        self.engine.display_size = (max(ix1 - ix0, 100), max(iy1 - iy0, 100))
        if self.video_id is not None:
            self.canvas.coords(self.video_id, (ix0 + ix1) // 2, (iy0 + iy1) // 2)

    def draw_ui(self):
        if self.L is None:
            return
        self.canvas.delete("ui")
        self.live = {}
        self.draw_header()
        self.draw_sidebar()
        self.draw_camera()
        self.draw_hero()
        self.draw_speed()
        self.draw_alerts()
        self.draw_modules()
        self.draw_footer_status()

    def draw_header(self):
        x0, y0, x1, y1 = self.L["header"]
        cy = (y0 + y1) // 2
        running = self.engine_state == "running"
        self.icon("wheel", x0 + 34, cy, 34, T.AQUA)
        self.text(x0 + 62, cy - 9, "DRIVEGUARD AI", 22, T.WHITE, T.FONT_NUM, bold=True)
        self.text(x0 + 62, cy + 13, "Intelligent Driver Behaviour & Road Safety Monitoring", 11, T.TEXT_DIM)

        self.icon("gear", x1 - 30, cy, 24, T.SOFT_BLUE)
        self.clock_id = self.text(x1 - 62, cy - 8, time.strftime("%H:%M:%S"), 19, T.WHITE,
                                  T.FONT_NUM, anchor="e", bold=True)
        self.date_id = self.text(x1 - 62, cy + 12, time.strftime("%a, %d %b %Y"), 11, T.TEXT_DIM, anchor="e")

        if (x1 - x0) > 900:
            px = x1 - 160
            label, colour = ("MONITORING ACTIVE", T.GREEN) if running else ("SYSTEM IDLE", T.SOFT_BLUE)
            px -= self.pill(px, cy, label, colour, "right") + 10
            self.pill(px, cy, "CAMERA ONLINE" if running else "CAMERA OFFLINE",
                      T.GREEN if running else T.IDLE_GREY, "right")

    def draw_sidebar(self):
        x0, y0, x1, y1 = self.L["sidebar"]
        wide = (x1 - x0) > 100
        self.nav_boxes = []
        y = y0 + 20
        if wide:
            self.text(x0 + 22, y, "NAVIGATION", 10, T.TEXT_FAINT)
            y += 20
        for page, label, icon_name in PAGES:
            top, bottom = y, y + 42
            active = page == self.active_page
            if active:
                round_rect(self.canvas, x0 + 8, top, x1 - 8, bottom, 12,
                           fill=T.mix(T.CYAN, T.PANEL, 0.22), outline=T.mix(T.CYAN, T.PANEL, 0.60), tags="ui")
                self.canvas.create_rectangle(x0 + 8, top + 9, x0 + 11, bottom - 9,
                                             fill=T.CYAN, width=0, tags="ui")
            mid = (top + bottom) // 2
            self.icon(icon_name, x0 + 34 if wide else (x0 + x1) // 2, mid, 22, T.AQUA if active else T.SOFT_BLUE)
            if wide:
                self.text(x0 + 56, mid, label, 13, T.WHITE if active else T.TEXT_DIM,
                          T.FONT_UI_BOLD if active else T.FONT_UI)
            self.nav_boxes.append((x0, top, x1, bottom, page, label))
            y += 50
        if wide:
            self.text(x0 + 22, y1 - 22, "Prototype build · Stage 7", 10, T.TEXT_FAINT)

    def draw_camera(self):
        x0, y0, x1, y1 = self.L["camera"]
        state = self.engine_state
        running = state == "running"
        self.text(x0 + 22, y0 + 24, "LIVE AI DRIVER MONITORING", 12, T.AQUA, T.FONT_UI_BOLD)
        if running:
            w = self.pill(x1 - 20, y0 + 24, "LIVE", T.GREEN, "right")
            if self.last:
                self.pill(x1 - 20 - w - 8, y0 + 24, f"{self.last['fps']:.0f} FPS", T.SOFT_BLUE, "right")
        else:
            self.pill(x1 - 20, y0 + 24, "OFFLINE", T.IDLE_GREY, "right")

        ix0, iy0, ix1, iy1 = self.camera_inner()
        ln = 28
        for cx, cy, dx, dy in ((ix0, iy0, 1, 1), (ix1, iy0, -1, 1), (ix0, iy1, 1, -1), (ix1, iy1, -1, -1)):
            self.canvas.create_line(cx, cy + dy * ln, cx, cy, cx + dx * ln, cy,
                                    fill=T.CYAN, width=3, tags="ui")

        mx, my = (ix0 + ix1) // 2, (iy0 + iy1) // 2
        if not running:
            self.icon("camera", mx, my - 30, 52, T.TEXT_FAINT)
            if state in ("starting", "stopping"):
                self.text(mx, my + 12, "Connecting to the webcam…" if state == "starting" else "Closing the webcam…",
                          17, T.WHITE, T.FONT_UI_BOLD, anchor="center")
                self.text(mx, my + 36, "The first start can take a few seconds", 11, T.TEXT_DIM, anchor="center")
            elif state == "error":
                self.text(mx, my + 12, "Camera problem", 17, T.WHITE, T.FONT_UI_BOLD, anchor="center")
                self.text(mx, my + 40, self.error_text, 11, T.TEXT_DIM, anchor="center", width=ix1 - ix0 - 40)
            else:
                self.text(mx, my + 12, "Camera feed will appear here", 17, T.WHITE, T.FONT_UI_BOLD, anchor="center")
                self.text(mx, my + 36, "Press START to begin monitoring", 11, T.TEXT_DIM, anchor="center")

        # big warning banner with the alert logo (most urgent alert, camera or speed)
        top = self.top_active()
        if top:
            a = ALERTS[top]
            bw = min(520, ix1 - ix0 - 40)
            bx0, by0 = mx - bw // 2, iy0 + 14
            round_rect(self.canvas, bx0, by0, bx0 + bw, by0 + 62, 16,
                       fill=T.mix(a["color"], "#0B1F3A", 0.30), outline=a["color"], width=2, tags="ui")
            self.icon(a["icon"], bx0 + 36, by0 + 31, 34, a["color"])
            self.text(bx0 + 66, by0 + 20, a["title"], 16, T.WHITE, T.FONT_UI_BOLD)
            self.text(bx0 + bw - 14, by0 + 20, a["level"], 11, a["color"], T.FONT_UI_BOLD, anchor="e")
            self.live["banner"] = self.text(bx0 + 66, by0 + 43, self.alert_detail(top, self.last), 12, T.TEXT_DIM)

        # calibration banner (3 seconds, near the bottom of the video)
        if running and time.time() < self.banner_until:
            label, colour = self.banner
            bw = len(label) * 8 + 40
            round_rect(self.canvas, mx - bw // 2, iy1 - 48, mx + bw // 2, iy1 - 16, 16,
                       fill=T.mix(colour, T.PANEL, 0.35), outline=colour, tags="ui")
            self.text(mx, iy1 - 32, label, 13, T.WHITE, T.FONT_UI_BOLD, anchor="center")

        # chips under the video
        if running and self.last:
            r = self.last
            chips = [("Face: OK" if r["face"] else "No face", T.GREEN if r["face"] else T.AMBER),
                     (f"Head: {short_dir(r['head_dir'])}", T.AQUA),
                     (f"Eyes: {short_dir(r['gaze_dir'])}", T.AQUA),
                     ("Calibrated" if self.calibrated else "Not calibrated",
                      T.GREEN if self.calibrated else T.IDLE_GREY)]
        else:
            chips = [("Face: —", T.IDLE_GREY), ("Head: —", T.IDLE_GREY),
                     ("Eyes: —", T.IDLE_GREY), ("Status: Idle", T.IDLE_GREY)]
        x = x0 + 22
        for label, colour in chips:
            x += self.pill(x, y1 - 26, label, colour) + 8

    def draw_hero(self):
        x0, y0, x1, y1 = self.L["hero"]
        cy = (y0 + y1) // 2
        title, colour, sub = self.hero_status()
        self.canvas.create_oval(x0 + 12, cy - 16, x0 + 44, cy + 16, outline=colour, width=2, tags="ui")
        self.icon("shield", x0 + 28, cy, 18, colour)
        if self.note:
            self.text(x0 + 58, y0 + 14, fit(self.note, 56), 10, T.AQUA)
        else:
            self.text(x0 + 58, y0 + 14, "DRIVER SAFETY STATUS", 10, T.TEXT_DIM)
            self.text(x1 - 14, y0 + 14, fit(sub, 30), 10, T.TEXT_DIM, anchor="e")
        self.text(x0 + 58, y0 + 35, title, 16, colour, T.FONT_NUM, bold=True)

    def draw_speed(self):
        x0, y0, x1, y1 = self.L["speed"]
        sp = self.sp
        self.speed_boxes = []

        self.text(x0 + 18, y0 + 17, "VEHICLE SPEED", 11, T.AQUA, T.FONT_UI_BOLD)
        self.live["speed_src"] = self.text(x0 + 112, y0 + 17, fit(self.speed.source_label(), 24), 10, T.TEXT_DIM)

        # DEMO / OBD-II switch
        sx = x1 - 14
        for label, mode in (("OBD-II", "obd"), ("DEMO", "demo")):
            w = len(label) * 7 + 18
            on = self.speed.mode == mode
            round_rect(self.canvas, sx - w, y0 + 7, sx, y0 + 27, 10,
                       fill=T.mix(T.CYAN, T.PANEL, 0.35 if on else 0.08),
                       outline=T.CYAN if on else T.mix(T.SOFT_BLUE, T.PANEL, 0.4), tags="ui")
            self.text(sx - w // 2, y0 + 17, label, 10, T.WHITE if on else T.TEXT_DIM,
                      T.FONT_UI_BOLD, anchor="center")
            self.speed_boxes.append((sx - w, y0 + 7, sx, y0 + 27, "mode_" + mode))
            sx -= w + 6

        # big speed number, zone and unit
        self.icon("speed", x0 + 32, y0 + 46, 30, T.AQUA)
        self.live["speed_num"] = self.text(x0 + 56, y0 + 46, self.speed_text(sp), 32,
                                           T.ORANGE_DEEP if sp["zone"] == "OVERSPEED" else T.WHITE,
                                           T.FONT_NUM, bold=True)
        self.live["speed_zone"] = self.text(x0 + 124, y0 + 38, sp["zone"], 12, ZONE_COLORS[sp["zone"]], T.FONT_UI_BOLD)
        self.text(x0 + 124, y0 + 54, "km/h", 10, T.TEXT_DIM)

        # - / + buttons (demo mode only)
        if self.speed.mode == "demo":
            for label, cx, action in (("−", x1 - 74, "demo_minus"), ("+", x1 - 34, "demo_plus")):
                self.canvas.create_oval(cx - 14, y0 + 32, cx + 14, y0 + 60,
                                        fill=T.mix(T.CYAN, T.PANEL, 0.25), outline=T.CYAN, tags="ui")
                self.text(cx, y0 + 46, label, 18, T.WHITE, T.FONT_UI_BOLD, anchor="center")
                self.speed_boxes.append((cx - 14, y0 + 32, cx + 14, y0 + 60, action))

        # zone bar with a moving marker (click or drag it in demo mode)
        bx0, bx1, by = x0 + 18, x1 - 18, y0 + 69
        limit = C.SPEED_LIMIT_KMH
        scale = limit * 1.5
        self.speed_bar = (bx0, bx1, by, scale)

        def px(v):
            return bx0 + (bx1 - bx0) * min(max(v, 0), scale) / scale

        segments = [(0, C.SPEED_LOW_KMH, T.mix(T.SOFT_BLUE, T.PANEL, 0.6)),
                    (C.SPEED_LOW_KMH, limit * C.SPEED_HIGH_FRACTION, T.GREEN),
                    (limit * C.SPEED_HIGH_FRACTION, limit, T.YELLOW),
                    (limit, scale, T.ORANGE_DEEP)]
        for a, b, colour in segments:
            self.canvas.create_rectangle(px(a), by - 3, px(b), by + 3, fill=colour, width=0, tags="ui")
        self.text(px(limit), by - 12, f"LIMIT {limit:.0f}", 9, T.TEXT_DIM, anchor="center")
        self.live["speed_marker"] = self.canvas.create_polygon(0, 0, 0, 0, 0, 0, fill=T.WHITE,
                                                               outline="", tags="ui")
        self.place_marker(sp["speed"])
        self.speed_boxes.append((bx0 - 4, by - 14, bx1 + 4, by + 10, "bar"))

    def draw_alerts(self):
        x0, y0, x1, y1 = self.L["alerts"]
        running = self.engine_state == "running"
        self.text(x0 + 18, y0 + 22, "SAFETY ALERT CENTER", 12, T.AQUA, T.FONT_UI_BOLD)
        self.text(x1 - 18, y0 + 22, f"Session alerts: {self.session_alerts}", 11, T.TEXT_DIM, anchor="e")

        y = y0 + 38
        shown = [n for n in ORDER if n in self.active][:2]
        if shown:
            for name in shown:
                a = ALERTS[name]
                round_rect(self.canvas, x0 + 14, y, x1 - 14, y + 38, 12,
                           fill=T.mix(a["color"], T.PANEL, 0.22), outline=a["color"], width=2, tags="ui")
                self.icon(a["icon"], x0 + 36, y + 19, 24, a["color"])
                self.text(x0 + 56, y + 12, a["title"], 12, T.WHITE, T.FONT_UI_BOLD)
                self.text(x1 - 24, y + 12, a["level"], 9, a["color"], T.FONT_UI_BOLD, anchor="e")
                self.live[f"row_{name}"] = self.text(x0 + 56, y + 27, self.alert_detail(name, self.last),
                                                     10, T.TEXT_DIM)
                y += 42
        else:
            self.icon("shield", x0 + 36, y + 19, 30, T.GREEN if running else T.SOFT_BLUE)
            self.text(x0 + 62, y + 12, "No active alerts", 13, T.WHITE, T.FONT_UI_BOLD)
            self.text(x0 + 62, y + 28, "Normal driving behaviour" if running else "Start monitoring to detect alerts",
                      10, T.TEXT_DIM)
            y += 42

        self.text(x0 + 18, y + 8, "RECENT EVENTS", 10, T.TEXT_FAINT)
        room = int((y1 - 8 - (y + 22)) / 16)
        if not self.events_log and room > 0:
            self.text(x0 + 18, y + 28, "No events yet", 10, T.TEXT_FAINT)
        for i, ev in enumerate(self.events_log[:max(room, 0)]):
            a = ALERTS[ev["name"]]
            ly = y + 28 + i * 16
            self.canvas.create_oval(x0 + 18, ly - 3, x0 + 24, ly + 3, fill=a["color"], width=0, tags="ui")
            tail = f"{ev['duration']:.1f} s" if ev["duration"] is not None else "active"
            self.text(x0 + 32, ly, f"{ev['time']}   {a['title'].title()}  ·  {tail}", 10, T.TEXT_DIM)

    def draw_modules(self):
        running = self.engine_state == "running"
        for (x0, y0, x1, y1), (key, alert, icon_name, title, planned) in zip(self.L["modules"], MODULES):
            h = y1 - y0
            active = alert in self.active if alert else False
            a_color = ALERTS[alert]["color"] if active else None
            if active:
                round_rect(self.canvas, x0 + 1, y0 + 1, x1 - 1, y1 - 1, 14,
                           fill="", outline=a_color, width=2, tags="ui")
            self.icon(icon_name, x0 + 17, y0 + h * 0.24, 16, a_color or (T.TEXT_FAINT if planned else T.CYAN))
            self.text(x0 + 31, y0 + h * 0.24, title, 10, T.TEXT_DIM if planned else T.WHITE, T.FONT_UI_BOLD)
            if planned:
                self.text(x0 + 10, y0 + h * 0.72, "Planned", 10, T.TEXT_FAINT)
                continue
            main, sub = self.module_values(key, self.last if running else None)
            self.live[f"{key}_main"] = self.text(x0 + 10, y0 + h * 0.54, main, 13, a_color or T.WHITE,
                                                 T.FONT_NUM, bold=True)
            self.live[f"{key}_sub"] = self.text(x0 + 10, y0 + h * 0.83, sub, 9, T.TEXT_FAINT)

    def draw_footer_status(self):
        x0, y0, x1, y1 = self.L["footer"]
        cy = (y0 + y1) // 2
        running = self.engine_state == "running"
        audio = self.audio.status()
        buttons_end = x0 + 16 + sum(w for _, w in self.buttons.values()) + 10 * (len(self.buttons) - 1)
        items = (("Camera", "Online" if running else "Offline", T.GREEN if running else T.IDLE_GREY),
                 ("Calibration", "Calibrated" if self.calibrated else "Pending",
                  T.GREEN if self.calibrated else T.IDLE_GREY),
                 ("Audio", audio, T.GREEN if audio in ("Beep + voice", "Voice only", "Beep only") else T.IDLE_GREY),
                 ("Monitoring", "Active" if running else "Idle", T.GREEN if running else T.IDLE_GREY))
        x = x1 - 20
        for label, value, dot in items:
            if x - 112 < buttons_end + 20:
                break
            self.canvas.create_oval(x - 112, cy - 4, x - 104, cy + 4, fill=dot, width=0, tags="ui")
            self.text(x - 96, cy - 9, label, 11, T.TEXT_DIM)
            self.text(x - 96, cy + 9, value, 12, T.WHITE, T.FONT_UI_BOLD)
            x -= 112


if __name__ == "__main__":
    DriveGuardApp().mainloop()