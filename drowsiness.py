import cv2
import mediapipe as mp
import numpy as np

# --- Settings you can tune later ---
EAR_THRESHOLD = 0.20      # below this, we treat the eye as closed
CLOSED_FRAMES_LIMIT = 20  # about 1 second at 20 to 30 frames per second

# --- Set up MediaPipe Face Mesh ---
mp_face_mesh = mp.solutions.face_mesh
face_mesh = mp_face_mesh.FaceMesh(
    max_num_faces=1,
    refine_landmarks=True,
    min_detection_confidence=0.5,
    min_tracking_confidence=0.5,
)

# Landmark numbers: p1 = left corner, p2/p3 = top lid, p4 = right corner, p5/p6 = bottom lid
LEFT_EYE = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33, 160, 158, 133, 153, 144]


def get_point(landmarks, index, width, height):
    """Turn a landmark into a (x, y) pixel position."""
    return np.array([landmarks[index].x * width, landmarks[index].y * height])


def eye_aspect_ratio(landmarks, eye_indices, width, height):
    """Calculate the EAR for one eye."""
    p1, p2, p3, p4, p5, p6 = [get_point(landmarks, i, width, height) for i in eye_indices]

    vertical_1 = np.linalg.norm(p2 - p6)   # distance between two points = height
    vertical_2 = np.linalg.norm(p3 - p5)
    horizontal = np.linalg.norm(p1 - p4)   # corner to corner = width

    return (vertical_1 + vertical_2) / (2.0 * horizontal)


# --- Open the webcam ---
cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    print("Could not open the webcam.")
    raise SystemExit

print("Running! Click on the video window, then press 'q' or Esc to quit.")

closed_frames = 0   # counts how many frames in a row the eyes were closed

while True:
    success, frame = cap.read()
    if not success:
        print("Could not read a frame.")
        break

    frame = cv2.flip(frame, 1)
    height, width, _ = frame.shape

    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    results = face_mesh.process(rgb_frame)

    if results.multi_face_landmarks:
        landmarks = results.multi_face_landmarks[0].landmark

        left_ear = eye_aspect_ratio(landmarks, LEFT_EYE, width, height)
        right_ear = eye_aspect_ratio(landmarks, RIGHT_EYE, width, height)
        ear = (left_ear + right_ear) / 2.0   # average of both eyes

        # Draw the eye points
        for index in LEFT_EYE + RIGHT_EYE:
            x = int(landmarks[index].x * width)
            y = int(landmarks[index].y * height)
            cv2.circle(frame, (x, y), 2, (0, 255, 0), -1)

        # Count how long the eyes stay closed
        if ear < EAR_THRESHOLD:
            closed_frames += 1
        else:
            closed_frames = 0

        # Show the numbers on screen
        cv2.putText(frame, f"EAR: {ear:.2f}", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
        cv2.putText(frame, f"Closed frames: {closed_frames}", (20, 75),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

        # Show the alert if eyes were closed too long
        if closed_frames >= CLOSED_FRAMES_LIMIT:
            cv2.putText(frame, "DROWSINESS ALERT!", (20, 130),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
    else:
        closed_frames = 0
        cv2.putText(frame, "No face found", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)

    cv2.imshow("Drowsiness Detection", frame)

    key = cv2.waitKey(1) & 0xFF
    if key == ord("q") or key == ord("Q") or key == 27:
        break

cap.release()
cv2.destroyAllWindows()