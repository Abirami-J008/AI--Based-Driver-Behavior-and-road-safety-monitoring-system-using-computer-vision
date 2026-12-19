"""DRIVEGUARD AI detection engine: the logic from monitor.py, running in a background thread."""
import os
import queue
import threading
import time

import cv2
import numpy as np

import config as C

# MediaPipe is loaded the first time you press START, so the window opens quickly
mp = None
mp_python = None
vision = None


def load_mediapipe():
    global mp, mp_python, vision
    if mp is None:
        import mediapipe as _mp
        from mediapipe.tasks import python as _python
        from mediapipe.tasks.python import vision as _vision
        mp, mp_python, vision = _mp, _python, _vision


# --- Landmark numbers (unchanged) ---
LEFT_EYE = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33, 160, 158, 133, 153, 144]
MOUTH_LEFT_CORNER = 78
MOUTH_RIGHT_CORNER = 308
MOUTH_PAIRS = [(81, 178), (13, 14), (311, 402)]
MOUTH_POINTS = [78, 308, 81, 178, 13, 14, 311, 402]
NOSE_TIP, FACE_LEFT, FACE_RIGHT, FOREHEAD, CHIN = 1, 234, 454, 10, 152
RIGHT_IRIS, LEFT_IRIS = 468, 473
RIGHT_EYE_BOX = (33, 133, 159, 145)
LEFT_EYE_BOX = (362, 263, 386, 374)
IRIS_POINTS = [468, 473]


def get_point(landmarks, index, width, height):
    return np.array([landmarks[index].x * width, landmarks[index].y * height])


def eye_aspect_ratio(landmarks, eye_indices, width, height):
    p1, p2, p3, p4, p5, p6 = [get_point(landmarks, i, width, height) for i in eye_indices]
    vertical_1 = np.linalg.norm(p2 - p6)
    vertical_2 = np.linalg.norm(p3 - p5)
    horizontal = np.linalg.norm(p1 - p4)
    return (vertical_1 + vertical_2) / (2.0 * horizontal)


def mouth_aspect_ratio(landmarks, width, height):
    left = get_point(landmarks, MOUTH_LEFT_CORNER, width, height)
    right = get_point(landmarks, MOUTH_RIGHT_CORNER, width, height)
    horizontal = np.linalg.norm(left - right)
    vertical_total = 0
    for top_index, bottom_index in MOUTH_PAIRS:
        top = get_point(landmarks, top_index, width, height)
        bottom = get_point(landmarks, bottom_index, width, height)
        vertical_total += np.linalg.norm(top - bottom)
    return vertical_total / (3.0 * horizontal)


def head_ratios(landmarks):
    nose, left, right = landmarks[NOSE_TIP], landmarks[FACE_LEFT], landmarks[FACE_RIGHT]
    top, bottom = landmarks[FOREHEAD], landmarks[CHIN]
    yaw_ratio = (nose.x - left.x) / (right.x - left.x)
    pitch_ratio = (nose.y - top.y) / (bottom.y - top.y)
    return yaw_ratio, pitch_ratio


def one_eye_gaze(landmarks, iris_index, box):
    corner_a, corner_b, top_lid, bottom_lid = box
    iris = landmarks[iris_index]
    x_min = min(landmarks[corner_a].x, landmarks[corner_b].x)
    x_max = max(landmarks[corner_a].x, landmarks[corner_b].x)
    gaze_x = (iris.x - x_min) / max(x_max - x_min, 1e-6)
    top_y, bottom_y = landmarks[top_lid].y, landmarks[bottom_lid].y
    gaze_y = (iris.y - top_y) / max(bottom_y - top_y, 1e-6)
    return gaze_x, gaze_y


def gaze_ratios(landmarks):
    rx, ry = one_eye_gaze(landmarks, RIGHT_IRIS, RIGHT_EYE_BOX)
    lx, ly = one_eye_gaze(landmarks, LEFT_IRIS, LEFT_EYE_BOX)
    return (rx + lx) / 2.0, (ry + ly) / 2.0


def draw_landmarks(frame, landmarks, width, height):
    """The same landmark dots as before: eyes green, mouth blue, iris red."""
    for index in LEFT_EYE + RIGHT_EYE:
        cv2.circle(frame, (int(landmarks[index].x * width), int(landmarks[index].y * height)), 2, (0, 255, 0), -1)
    for index in MOUTH_POINTS:
        cv2.circle(frame, (int(landmarks[index].x * width), int(landmarks[index].y * height)), 2, (255, 0, 0), -1)
    for index in IRIS_POINTS:
        cv2.circle(frame, (int(landmarks[index].x * width), int(landmarks[index].y * height)), 3, (0, 0, 255), -1)


class DetectionEngine:
    """Runs the camera and all detection in its own thread. The window only reads the results."""

    def __init__(self):
        self.frames = queue.Queue(maxsize=1)   # holds only the newest result
        self.events = queue.Queue()            # state messages: starting, running, stopped, error
        self.display_size = (640, 480)         # the window tells us how big the picture should be
        self._commands = queue.Queue()
        self._stop = threading.Event()
        self._thread = None

    # ---------- called by the window ----------
    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.is_running():
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return True

    def stop(self, wait=False):
        self._stop.set()
        if wait and self._thread is not None:
            self._thread.join(timeout=4)

    def calibrate(self):
        self._commands.put("calibrate")

    # ---------- inside the background thread ----------
    def _publish(self, result):
        try:
            self.frames.get_nowait()           # throw away an old result nobody picked up
        except queue.Empty:
            pass
        self.frames.put_nowait(result)

    def _run(self):
        cap = face_mesh = detector = None
        failed = False
        try:
            self.events.put(("state", "starting", "Loading AI models and opening the camera..."))
            if not os.path.exists(C.MODEL_FILE):
                raise RuntimeError("Model file efficientdet_lite0.tflite was not found in the project folder.")
            load_mediapipe()
            cap = cv2.VideoCapture(C.CAMERA_INDEX, cv2.CAP_DSHOW)
            if not cap.isOpened():
                raise RuntimeError("Could not open the webcam. Close other apps that use it and try again.")
                            # ask the camera for a wide HD picture (falls back to its own size if unsupported)
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, C.CAMERA_WIDTH)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, C.CAMERA_HEIGHT)
            face_mesh = mp.solutions.face_mesh.FaceMesh(
                max_num_faces=1, refine_landmarks=True,
                min_detection_confidence=0.5, min_tracking_confidence=0.5)
            with open(C.MODEL_FILE, "rb") as model_file:
                model_bytes = model_file.read()
            detector = vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                base_options=mp_python.BaseOptions(model_asset_buffer=model_bytes),
                score_threshold=C.PHONE_SCORE, category_allowlist=["cell phone"], max_results=3))
            self.events.put(("state", "running", "Monitoring started."))
            self._loop(cap, face_mesh, detector)
        except Exception as error:
            failed = True
            self.events.put(("state", "error", str(error)))
        finally:
            if cap is not None:
                cap.release()
            if face_mesh is not None:
                face_mesh.close()
            if detector is not None:
                detector.close()
            if not failed:
                self.events.put(("state", "stopped", "Monitoring stopped."))

    def _loop(self, cap, face_mesh, detector):
        timers = {}

        def held_for(name, condition):
            now = time.time()
            if condition:
                timers.setdefault(name, now)
                return now - timers[name]
            timers.pop(name, None)
            return 0.0

        yawn_count, yawn_counted = 0, False
        phone_hits, phone_boxes, frame_number = 0, [], 0
        yaw_center, pitch_center = 0.5, 0.55
        gaze_center_x, gaze_center_y = 0.5, 0.5
        smooth_gaze, last_head = None, None
        fps, last_time = 0.0, time.time()

        while not self._stop.is_set():
            success, frame = cap.read()
            if not success:
                raise RuntimeError("Lost the connection to the webcam.")
            frame = cv2.flip(frame, 1)
            height, width, _ = frame.shape
            frame_number += 1

            # --- commands from the window (calibration) ---
            while True:
                try:
                    command = self._commands.get_nowait()
                except queue.Empty:
                    break
                if command == "calibrate":
                    if last_head is not None:
                        yaw_center, pitch_center = last_head
                        if smooth_gaze is not None:
                            gaze_center_x, gaze_center_y = smooth_gaze
                        print(f"[engine] calibrated: head=({yaw_center:.2f}, {pitch_center:.2f}) "
                              f"eyes=({gaze_center_x:.2f}, {gaze_center_y:.2f})")
                        self.events.put(("calibrated", True, "Calibrated. This is now your straight-ahead position."))
                    else:
                        self.events.put(("calibrated", False, "Calibration failed: no face found. Look at the camera."))

            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

            # --- phone detection (every few frames) ---
            if frame_number % C.DETECT_EVERY == 0:
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
                detection_result = detector.detect(mp_image)
                phone_boxes = []
                for detection in detection_result.detections:
                    box = detection.bounding_box
                    phone_boxes.append((box.origin_x, box.origin_y, box.width, box.height,
                                        detection.categories[0].score))
                phone_hits = phone_hits + 1 if phone_boxes else 0
            phone_alert = phone_hits >= C.PHONE_HITS_LIMIT
            phone_conf = max((b[4] for b in phone_boxes), default=None)
            phone_secs = held_for("phone", bool(phone_boxes))

            for (x, y, w, h, score) in phone_boxes:
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 255), 2)
                cv2.putText(frame, f"Phone {score:.2f}", (x, max(y - 8, 15)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)

            # --- face analysis ---
            face_found = False
            ear = mar = gx = gy = None
            direction = gaze_dir = None
            closed_secs = away_secs = gaze_secs = yawn_secs = 0.0
            drowsy = yawning = distracted = gaze_distracted = False

            results = face_mesh.process(rgb_frame)
            if results.multi_face_landmarks:
                face_found = True
                landmarks = results.multi_face_landmarks[0].landmark

                ear = (eye_aspect_ratio(landmarks, LEFT_EYE, width, height)
                       + eye_aspect_ratio(landmarks, RIGHT_EYE, width, height)) / 2.0
                eyes_closed = ear < C.EAR_THRESHOLD
                closed_secs = held_for("closed", eyes_closed)
                drowsy = closed_secs >= C.DROWSY_SECONDS

                mar = mouth_aspect_ratio(landmarks, width, height)
                mouth_open = mar > C.MAR_THRESHOLD
                yawn_secs = held_for("yawn", mouth_open)
                yawning = yawn_secs >= C.YAWN_SECONDS
                if not mouth_open:
                    yawn_counted = False
                if yawning and not yawn_counted:
                    yawn_count += 1
                    yawn_counted = True

                last_head = head_ratios(landmarks)
                yaw_offset = last_head[0] - yaw_center
                pitch_offset = last_head[1] - pitch_center
                direction = "Forward"
                if abs(yaw_offset) > C.YAW_LIMIT:
                    direction = "Looking LEFT" if yaw_offset < 0 else "Looking RIGHT"
                elif abs(pitch_offset) > C.PITCH_LIMIT:
                    direction = "Head DOWN" if pitch_offset > 0 else "Head UP"
                away_secs = held_for("head", direction != "Forward")
                distracted = away_secs >= C.DISTRACTION_SECONDS

                if not eyes_closed:
                    raw_x, raw_y = gaze_ratios(landmarks)
                    if smooth_gaze is None:
                        smooth_gaze = (raw_x, raw_y)
                    else:
                        smooth_gaze = (0.7 * smooth_gaze[0] + 0.3 * raw_x, 0.7 * smooth_gaze[1] + 0.3 * raw_y)
                gx, gy = (0.5, 0.5) if smooth_gaze is None else smooth_gaze
                gaze_dir = "Forward"
                if abs(gx - gaze_center_x) > C.GAZE_X_LIMIT:
                    gaze_dir = "Eyes LEFT" if gx - gaze_center_x < 0 else "Eyes RIGHT"
                elif abs(gy - gaze_center_y) > C.GAZE_Y_LIMIT:
                    gaze_dir = "Eyes UP" if gy - gaze_center_y < 0 else "Eyes DOWN"

                gaze_away = direction == "Forward" and not eyes_closed and gaze_dir != "Forward"
                gaze_secs = held_for("gaze", gaze_away)
                gaze_distracted = gaze_secs >= C.GAZE_SECONDS

                draw_landmarks(frame, landmarks, width, height)
            else:
                last_head = None
                yawn_counted = False
                for name in ("closed", "yawn", "head", "gaze"):
                    held_for(name, False)
                                
            
                                  # --- picture for the window: fill the panel, cropping only a little at the edges ---
            shown = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            dw, dh = max(self.display_size[0], 50), max(self.display_size[1], 50)
            fit_scale = min(dw / width, dh / height)
            cover_scale = max(dw / width, dh / height)
            scale = cover_scale if cover_scale <= fit_scale * 1.25 else fit_scale
            new_w, new_h = int(width * scale), int(height * scale)
            interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
            shown = cv2.resize(shown, (new_w, new_h), interpolation=interp)
            if new_w > dw or new_h > dh:               # crop the extra evenly from both sides
                x_off, y_off = max((new_w - dw) // 2, 0), max((new_h - dh) // 2, 0)
                shown = shown[y_off:y_off + min(new_h, dh), x_off:x_off + min(new_w, dw)]
            shown = np.ascontiguousarray(shown)

            now = time.time()
            dt = now - last_time
            last_time = now
            if dt > 0:
                fps = 1.0 / dt if fps == 0 else 0.9 * fps + 0.1 / dt

            self._publish(dict(
                image=shown, fps=fps, face=face_found,
                ear=ear, mar=mar, head_dir=direction, gaze_dir=gaze_dir, gaze_x=gx, gaze_y=gy,
                closed_secs=closed_secs, away_secs=away_secs, gaze_secs=gaze_secs, yawn_secs=yawn_secs,
                yawn_count=yawn_count, phone_conf=phone_conf, phone_secs=phone_secs,
                drowsy=drowsy, yawning=yawning, distracted=distracted,
                gaze_distracted=gaze_distracted, phone_alert=phone_alert))