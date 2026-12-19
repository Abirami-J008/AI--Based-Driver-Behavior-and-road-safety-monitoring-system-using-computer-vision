"""All settings in one place. These are the same values you tuned in monitor.py."""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_FILE = os.path.join(BASE_DIR, "efficientdet_lite0.tflite")
CAMERA_INDEX = 0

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

# --- Phone detection ---
PHONE_SCORE = 0.30          # how sure the AI must be that it's a phone (0 to 1)
DETECT_EVERY = 3            # run the phone detector on every 3rd frame
PHONE_HITS_LIMIT = 4        # phone seen this many detections in a row = alert
# --- Camera picture size (wide HD; the camera falls back if it can't do this) ---
CAMERA_WIDTH = 1280
CAMERA_HEIGHT = 720
# --- Sound and voice ---
ALERT_COOLDOWN = 2.0        # beep-only mode: seconds before a beep can repeat
VOICE_ENABLED = True        # set to False to use beeps only
VOICE_INDEX = None          # or a number from the voice list to pick a voice
VOICE_RATE = -1             # speaking speed: 0 = normal, -10 = slowest, 10 = fastest
VOICE_COOLDOWN = 5.0        # seconds after she finishes before the same alert repeats
FEMALE_NAMES = ["zira", "heera", "hazel", "susan", "eva", "linda", "catherine"]

# --- What the voice says (you can change the wording) ---
VOICE_MESSAGES = {
    "drowsiness": "Drowsiness detected. Your eyes have been closed too long. Please stay alert.",
    "phone": "Phone usage detected. Please put your phone away and watch the road.",
    "yawn": "Yawning detected. You seem tired. Consider taking a break.",
}
HEAD_PHRASES = {
    "Looking LEFT": "looking to the left", "Looking RIGHT": "looking to the right",
    "Head DOWN": "looking down", "Head UP": "looking up",
}
GAZE_PHRASES = {
    "Eyes LEFT": "to the left", "Eyes RIGHT": "to the right",
    "Eyes UP": "upward", "Eyes DOWN": "downward",
}
# --- Vehicle speed ---
SPEED_LIMIT_KMH = 80          # above this speed = OVERSPEED alert
SPEED_HIGH_FRACTION = 0.90    # from 90% of the limit the zone is HIGH (early warning)
SPEED_LOW_KMH = 20            # below this the zone is LOW
SPEED_ALERT_SECONDS = 2.0     # must stay over the limit this long before the alarm
SPEED_MODE = "demo"           # start in "demo" or "obd"
DEMO_STEP_KMH = 5             # arrow keys change the demo speed by this much
OBD_PORT = None               # None = find the adapter automatically, or e.g. "COM5"
OVERSPEED_VOICE = ("Overspeed detected. You are driving at {speed} kilometres per hour. "
                   "The limit is {limit}. Please slow down.")