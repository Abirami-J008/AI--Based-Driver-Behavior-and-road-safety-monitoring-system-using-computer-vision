import os
import queue
import threading
import time
import cv2
import mediapipe as mp
import numpy as np
import pygame
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

# --- Time settings (in seconds) ---
DROWSY_SECONDS = 3.0        # eyes closed this long = drowsiness alert
DISTRACTION_SECONDS = 3.0   # head turned away this long = distraction alert
GAZE_SECONDS = 2.0          # eyes staring away (head straight) this long = alert
YAWN_SECONDS = 0.6          # mouth wide open this long = a yawn

# --- Sensitivity settings ---
EAR_THRESHOLD = 0.20        # below this, the eye is closed
MAR_THRESHOLD = 0.60        # above this, the mouth is wide open
YAW_LIMIT = 0.15            # head turn left/right allowed
PITCH_LIMIT = 0.10          # head tilt up/down allowed
GAZE_X_LIMIT = 0.12         # eyes left/right allowed
GAZE_Y_LIMIT = 0.20         # eyes up/down allowed

PHONE_SCORE = 0.30          # how sure the AI must be that it's a phone (0 to 1)
DETECT_EVERY = 3            # run the phone detector on every 3rd frame
PHONE_HITS_LIMIT = 4        # phone seen this many detections in a row = alert

# --- Sound and voice settings ---
ALERT_COOLDOWN = 2.0        # beep-only mode: seconds before a beep can repeat
VOICE_ENABLED = True        # set to False to use beeps only
VOICE_INDEX = None          # or a number from the voice list to pick a voice
VOICE_RATE = -1         # speaking speed (default is about 200)
VOICE_COOLDOWN = 5.0        # seconds after she finishes before the same alert repeats
FEMALE_NAMES = ["zira", "heera", "hazel", "susan", "eva", "linda", "catherine"]

# --- What the voice says (you can change the wording) ---
VOICE_MESSAGES = {
    "drowsiness": "Drowsiness detected. Your eyes have been closed too long. Please stay alert.",
    "phone": "Phone usage detected. Please put your phone away and watch the road.",
    "yawn": "Yawning detected. You seem tired. Consider taking a break.",
}
HEAD_PHRASES = {
    "Looking LEFT": "looking to the left",
    "Looking RIGHT": "looking to the right",
    "Head DOWN": "looking down",
    "Head UP": "looking up",
}
GAZE_PHRASES = {
    "Eyes LEFT": "to the left",
    "Eyes RIGHT": "to the right",
    "Eyes UP": "upward",
    "Eyes DOWN": "downward",
}

# --- Check the phone model file exists ---
MODEL_FILE = "efficientdet_lite0.tflite"
if not os.path.exists(MODEL_FILE):
    print(f"Model file '{MODEL_FILE}' not found in this folder.")
    print("Download it and put it next to monitor.py, then run again.")
    raise SystemExit

# --- Set up the beep system ---
sound_ok = True
try:
    pygame.mixer.init(frequency=44100, size=-16, channels=1)
except pygame.error as error:
    print("Could not start the sound system:", error)
    sound_ok = False


def make_wave(freq, duration, volume=0.6):
    """Create a beep as a list of numbers (a sine wave). freq=0 gives silence."""
    sample_rate = 44100
    t = np.linspace(0, duration, int(sample_rate * duration), False)
    wave = np.sin(2 * np.pi * freq * t)
    envelope = np.clip(np.minimum(t, duration - t) * 50, 0, 1)
    return (wave * envelope * volume * 32767).astype(np.int16)


def to_sound(audio):
    """Turn the list of numbers into a pygame Sound."""
    channels = pygame.mixer.get_init()[2]
    if channels == 2:
        audio = np.column_stack((audio, audio))
    return pygame.sndarray.make_sound(audio)


SOUNDS = {}
if sound_ok:
    SOUNDS = {
        "drowsiness": to_sound(make_wave(1000, 0.8)),
        "phone": to_sound(np.concatenate([
            make_wave(1300, 0.2), make_wave(0, 0.1), make_wave(1300, 0.2)])),
        "distraction": to_sound(make_wave(800, 0.4)),
        "gaze": to_sound(np.concatenate([
            make_wave(650, 0.25), make_wave(0, 0.1), make_wave(650, 0.25)])),
        "yawn": to_sound(make_wave(500, 0.3)),
    }

# --- Set up the voice system (runs in its own thread) ---
muted = False
voice_ok = False                      # becomes True when the voice is ready
voice_ready = threading.Event()       # set when the voice thread finished starting
speech_busy = threading.Event()       # set while a message is waiting or being spoken
speech_queue = queue.Queue(maxsize=1)
last_spoken = {}                      # when each alert last finished speaking
last_played = {}                      # when each beep last played (beep-only mode)


def pick_female_voice_index(names, voices):
    """Find the number of a female voice. Returns None if there is none."""
    # 1) a voice that reports itself as Female
    for i in range(len(names)):
        try:
            if str(voices.Item(i).GetAttribute("Gender")).lower().startswith("f"):
                return i
        except Exception:
            pass
    # 2) a voice with a well-known female name
    for hint in FEMALE_NAMES:
        for i, name in enumerate(names):
            if hint in name.lower():
                return i
    return None


def speech_worker():
    """Background thread: waits for messages and speaks them one by one."""
    global voice_ok
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()      # needed to use Windows speech inside a thread
        speaker = win32com.client.Dispatch("SAPI.SpVoice")
        voices = speaker.GetVoices()
        names = [voices.Item(i).GetDescription() for i in range(voices.Count)]

        if VOICE_INDEX is not None:
            index = VOICE_INDEX
        else:
            index = pick_female_voice_index(names, voices)

        if index is not None:
            speaker.Voice = voices.Item(index)
            print(f"Voice: {names[index]}")
        else:
            print("No female voice found, using the default voice.")
        speaker.Rate = VOICE_RATE
        speaker.Volume = 100
        voice_ok = True
    except Exception as error:
        print("Voice not available, using beeps only:", error)
        voice_ready.set()
        return

    voice_ready.set()

    while True:
        item = speech_queue.get()
        if item is None:                  # None means "stop"
            break
        name, message, delay = item
        try:
            time.sleep(delay)             # let the beep finish first
            if not muted:
                speaker.Speak(message)    # waits here until she finishes
        except Exception as error:
            print("Voice error:", error)
        last_spoken[name] = time.time()
        speech_busy.clear()

    pythoncom.CoUninitialize()
   

if VOICE_ENABLED:
    speech_thread = threading.Thread(target=speech_worker, daemon=True)
    speech_thread.start()
    voice_ready.wait(timeout=5)           # wait until the voice has started
else:
    print("Voice is turned off (VOICE_ENABLED = False).")


def raise_alert(name, message):
    """Beep and speak an alert (or just beep if the voice isn't available)."""
    if muted:
        return
    now = time.time()

    if voice_ok:
        if speech_busy.is_set():
            return                                    # she is already talking
        if now - last_spoken.get(name, 0) < VOICE_COOLDOWN:
            return                                    # spoke about this recently
        delay = 0.0
        if sound_ok and not pygame.mixer.get_busy():
            SOUNDS[name].play()
            delay = SOUNDS[name].get_length() + 0.1
        speech_busy.set()
        try:
            speech_queue.put_nowait((name, message, delay))
        except queue.Full:
            speech_busy.clear()
    else:
        # Beep-only mode (same as before)
        if not sound_ok or pygame.mixer.get_busy():
            return
        if now - last_played.get(name, 0) < ALERT_COOLDOWN:
            return
        SOUNDS[name].play()
        last_played[name] = now


# --- Timers: measure how many seconds something has been true in a row ---
timers = {}


def held_for(name, condition):
    """Returns how many seconds 'condition' has been True without a break."""
    now = time.time()
    if condition:
        if name not in timers:
            timers[name] = now
        return now - timers[name]
    timers.pop(name, None)
    return 0.0


# --- Set up the phone detector ---
detector_options = vision.ObjectDetectorOptions(
    base_options=mp_python.BaseOptions(model_asset_path=MODEL_FILE),
    score_threshold=PHONE_SCORE,
    category_allowlist=["cell phone"],
    max_results=3,
)
phone_detector = vision.ObjectDetector.create_from_options(detector_options)

# --- Set up MediaPipe Face Mesh ---
mp_face_mesh = mp.solutions.face_mesh
face_mesh = mp_face_mesh.FaceMesh(
    max_num_faces=1,
    refine_landmarks=True,      # needed for the iris (gaze) points
    min_detection_confidence=0.5,
    min_tracking_confidence=0.5,
)

# --- Landmark numbers ---
LEFT_EYE = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33, 160, 158, 133, 153, 144]
MOUTH_LEFT_CORNER = 78
MOUTH_RIGHT_CORNER = 308
MOUTH_PAIRS = [(81, 178), (13, 14), (311, 402)]
MOUTH_POINTS = [78, 308, 81, 178, 13, 14, 311, 402]

NOSE_TIP = 1
FACE_LEFT = 234
FACE_RIGHT = 454
FOREHEAD = 10
CHIN = 152

# Iris centers, and (corner, corner, top lid, bottom lid) for each eye
RIGHT_IRIS = 468
LEFT_IRIS = 473
RIGHT_EYE_BOX = (33, 133, 159, 145)
LEFT_EYE_BOX = (362, 263, 386, 374)
IRIS_POINTS = [468, 473]


def get_point(landmarks, index, width, height):
    """Turn a landmark into an (x, y) pixel position."""
    return np.array([landmarks[index].x * width, landmarks[index].y * height])


def eye_aspect_ratio(landmarks, eye_indices, width, height):
    """EAR: how open one eye is."""
    p1, p2, p3, p4, p5, p6 = [get_point(landmarks, i, width, height) for i in eye_indices]
    vertical_1 = np.linalg.norm(p2 - p6)
    vertical_2 = np.linalg.norm(p3 - p5)
    horizontal = np.linalg.norm(p1 - p4)
    return (vertical_1 + vertical_2) / (2.0 * horizontal)


def mouth_aspect_ratio(landmarks, width, height):
    """MAR: how open the mouth is."""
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
    """Returns (yaw_ratio, pitch_ratio) for the head position."""
    nose = landmarks[NOSE_TIP]
    left = landmarks[FACE_LEFT]
    right = landmarks[FACE_RIGHT]
    top = landmarks[FOREHEAD]
    bottom = landmarks[CHIN]

    yaw_ratio = (nose.x - left.x) / (right.x - left.x)
    pitch_ratio = (nose.y - top.y) / (bottom.y - top.y)
    return yaw_ratio, pitch_ratio


def one_eye_gaze(landmarks, iris_index, box):
    """Where the iris sits inside one eye. About 0.5 means looking straight."""
    corner_a, corner_b, top_lid, bottom_lid = box
    iris = landmarks[iris_index]

    x_min = min(landmarks[corner_a].x, landmarks[corner_b].x)
    x_max = max(landmarks[corner_a].x, landmarks[corner_b].x)
    gaze_x = (iris.x - x_min) / max(x_max - x_min, 1e-6)

    top_y = landmarks[top_lid].y
    bottom_y = landmarks[bottom_lid].y
    gaze_y = (iris.y - top_y) / max(bottom_y - top_y, 1e-6)
    return gaze_x, gaze_y


def gaze_ratios(landmarks):
    """Average gaze of both eyes: (gaze_x, gaze_y)."""
    rx, ry = one_eye_gaze(landmarks, RIGHT_IRIS, RIGHT_EYE_BOX)
    lx, ly = one_eye_gaze(landmarks, LEFT_IRIS, LEFT_EYE_BOX)
    return (rx + lx) / 2.0, (ry + ly) / 2.0


# --- Open the webcam ---
cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    print("Could not open the webcam.")
    raise SystemExit

print("Running! Click on the video window.")
print("Sit normally, look straight at the road and press 'c' to calibrate.")
print("Press 'm' to mute/unmute the sound. Press 'q' or Esc to quit.")

yawn_count = 0
yawn_counted = False

phone_hits = 0
phone_boxes = []
frame_number = 0

# "Center" values: your head and eyes when looking straight ahead
yaw_center = 0.5
pitch_center = 0.55
gaze_center_x = 0.5
gaze_center_y = 0.5
smooth_gaze = None      # gaze numbers smoothed over a few frames

while True:
    success, frame = cap.read()
    if not success:
        print("Could not read a frame.")
        break

    frame = cv2.flip(frame, 1)
    height, width, _ = frame.shape
    frame_number += 1

    # Reset every frame; set when a danger is found
    drowsy = False
    yawning = False
    distracted = False
    gaze_distracted = False
    closed_secs = 0.0
    away_secs = 0.0
    gaze_secs = 0.0
    direction = "Forward"
    gaze_dir = "Forward"

    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    # --- Phone detection (only every few frames to keep things fast) ---
    if frame_number % DETECT_EVERY == 0:
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        detection_result = phone_detector.detect(mp_image)

        phone_boxes = []
        for detection in detection_result.detections:
            box = detection.bounding_box
            score = detection.categories[0].score
            phone_boxes.append((box.origin_x, box.origin_y, box.width, box.height, score))

        if phone_boxes:
            phone_hits += 1
        else:
            phone_hits = 0

    phone_alert = phone_hits >= PHONE_HITS_LIMIT

    for (x, y, w, h, score) in phone_boxes:
        cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 255), 2)
        cv2.putText(frame, f"Phone {score:.2f}", (x, max(y - 8, 15)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)

    # --- Face analysis ---
    results = face_mesh.process(rgb_frame)

    if results.multi_face_landmarks:
        landmarks = results.multi_face_landmarks[0].landmark

        # Eyes closed?
        left_ear = eye_aspect_ratio(landmarks, LEFT_EYE, width, height)
        right_ear = eye_aspect_ratio(landmarks, RIGHT_EYE, width, height)
        ear = (left_ear + right_ear) / 2.0
        eyes_closed = ear < EAR_THRESHOLD

        closed_secs = held_for("closed", eyes_closed)
        drowsy = closed_secs >= DROWSY_SECONDS

        # Yawning?
        mar = mouth_aspect_ratio(landmarks, width, height)
        mouth_open = mar > MAR_THRESHOLD

        yawn_secs = held_for("yawn", mouth_open)
        yawning = yawn_secs >= YAWN_SECONDS
        if not mouth_open:
            yawn_counted = False
        if yawning and not yawn_counted:
            yawn_count += 1
            yawn_counted = True

        # Head direction
        yaw_ratio, pitch_ratio = head_ratios(landmarks)
        yaw_offset = yaw_ratio - yaw_center
        pitch_offset = pitch_ratio - pitch_center

        if abs(yaw_offset) > YAW_LIMIT:
            direction = "Looking LEFT" if yaw_offset < 0 else "Looking RIGHT"
        elif abs(pitch_offset) > PITCH_LIMIT:
            direction = "Head DOWN" if pitch_offset > 0 else "Head UP"

        away_secs = held_for("head", direction != "Forward")
        distracted = away_secs >= DISTRACTION_SECONDS

        # Eye gaze (only updated while the eyes are open)
        if not eyes_closed:
            gaze_x, gaze_y = gaze_ratios(landmarks)
            if smooth_gaze is None:
                smooth_gaze = (gaze_x, gaze_y)
            else:
                smooth_gaze = (0.7 * smooth_gaze[0] + 0.3 * gaze_x,
                               0.7 * smooth_gaze[1] + 0.3 * gaze_y)

        gx, gy = (0.5, 0.5) if smooth_gaze is None else smooth_gaze
        gx_offset = gx - gaze_center_x
        gy_offset = gy - gaze_center_y
        if abs(gx_offset) > GAZE_X_LIMIT:
            gaze_dir = "Eyes LEFT" if gx_offset < 0 else "Eyes RIGHT"
        elif abs(gy_offset) > GAZE_Y_LIMIT:
            gaze_dir = "Eyes UP" if gy_offset < 0 else "Eyes DOWN"

        # Gaze distraction: head straight, eyes open, but eyes looking away
        gaze_away = (direction == "Forward") and (not eyes_closed) and (gaze_dir != "Forward")
        gaze_secs = held_for("gaze", gaze_away)
        gaze_distracted = gaze_secs >= GAZE_SECONDS

        # Draw the points
        for index in LEFT_EYE + RIGHT_EYE:
            x = int(landmarks[index].x * width)
            y = int(landmarks[index].y * height)
            cv2.circle(frame, (x, y), 2, (0, 255, 0), -1)

        for index in MOUTH_POINTS:
            x = int(landmarks[index].x * width)
            y = int(landmarks[index].y * height)
            cv2.circle(frame, (x, y), 2, (255, 0, 0), -1)

        for index in IRIS_POINTS:
            x = int(landmarks[index].x * width)
            y = int(landmarks[index].y * height)
            cv2.circle(frame, (x, y), 3, (0, 0, 255), -1)

        # Show the numbers
        cv2.putText(frame, f"EAR: {ear:.2f}   MAR: {mar:.2f}   Yawns: {yawn_count}", (20, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.putText(frame, f"Head: {direction}", (20, 58),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        cv2.putText(frame, f"Eyes: {gaze_dir} (x {gx:.2f}, y {gy:.2f})", (20, 86),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
        cv2.putText(frame,
                    f"Closed {closed_secs:.1f}s | Head away {away_secs:.1f}s | Gaze away {gaze_secs:.1f}s",
                    (20, 114), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)
    else:
        # No face: reset all timers
        held_for("closed", False)
        held_for("yawn", False)
        held_for("head", False)
        held_for("gaze", False)
        yawn_counted = False
        cv2.putText(frame, "No face found", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)

    # --- Alert text ---
    if drowsy:
        cv2.putText(frame, "DROWSINESS ALERT!", (20, 170),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 3)
    if yawning:
        cv2.putText(frame, "YAWNING!", (20, 210),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 165, 255), 3)
    if distracted:
        cv2.putText(frame, "DISTRACTED! HEAD AWAY", (20, 250),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 3)
    if gaze_distracted:
        cv2.putText(frame, "EYES OFF THE ROAD!", (20, 290),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 3)
    if phone_alert:
        cv2.putText(frame, "PHONE USAGE ALERT!", (20, 330),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 3)

    # --- Alert sounds and voice (most urgent first, only one at a time) ---
    if drowsy:
        raise_alert("drowsiness", VOICE_MESSAGES["drowsiness"])
    elif phone_alert:
        raise_alert("phone", VOICE_MESSAGES["phone"])
    elif distracted:
        phrase = HEAD_PHRASES.get(direction, "looking away")
        raise_alert("distraction", f"Distraction detected. You are {phrase}. Please face the road.")
    elif gaze_distracted:
        phrase = GAZE_PHRASES.get(gaze_dir, "away")
        raise_alert("gaze", f"Your eyes are off the road, looking {phrase}. Please look ahead.")
    elif yawning:
        raise_alert("yawn", VOICE_MESSAGES["yawn"])

    if muted:
        status = "Sound: OFF (muted)"
    else:
        status = f"Sound: ON   Voice: {'ON' if voice_ok else 'OFF'}"
    cv2.putText(frame, status, (20, height - 20),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 2)

    cv2.imshow("Driver Monitor", frame)

    key = cv2.waitKey(1) & 0xFF
    if key == ord("q") or key == ord("Q") or key == 27:
        break
    elif key == ord("m") or key == ord("M"):
        muted = not muted
    elif key == ord("c") or key == ord("C"):
        # Calibrate: remember your straight-ahead head position and eye position
        if results.multi_face_landmarks:
            yaw_center, pitch_center = head_ratios(results.multi_face_landmarks[0].landmark)
            if smooth_gaze is not None:
                gaze_center_x, gaze_center_y = smooth_gaze
            print(f"Calibrated! head=({yaw_center:.2f}, {pitch_center:.2f}) "
                  f"eyes=({gaze_center_x:.2f}, {gaze_center_y:.2f})")

# --- Clean exit ---
try:
    speech_queue.put_nowait(None)
except queue.Full:
    pass
cap.release()
cv2.destroyAllWindows()
if sound_ok:
    pygame.mixer.quit()