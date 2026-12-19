import cv2
import mediapipe as mp

# --- Set up MediaPipe Face Mesh ---
mp_face_mesh = mp.solutions.face_mesh
face_mesh = mp_face_mesh.FaceMesh(
    max_num_faces=1,              # we only need the driver's face
    refine_landmarks=True,        # more accurate eyes and lips
    min_detection_confidence=0.5,
    min_tracking_confidence=0.5,
)

# --- Landmark numbers for each part of the face ---
LEFT_EYE = [362, 385, 387, 263, 373, 380]
RIGHT_EYE = [33, 160, 158, 133, 153, 144]
MOUTH = [78, 81, 13, 311, 308, 402, 14, 178]

# --- Open the webcam ---
cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    print("Could not open the webcam.")
    raise SystemExit

print("Running! Click on the video window, then press 'q' or Esc to quit.")

while True:
    success, frame = cap.read()
    if not success:
        print("Could not read a frame.")
        break

    frame = cv2.flip(frame, 1)                  # mirror the image, like a mirror
    height, width, _ = frame.shape

    # MediaPipe needs RGB colours, but OpenCV gives BGR, so we convert
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    results = face_mesh.process(rgb_frame)

    if results.multi_face_landmarks:
        landmarks = results.multi_face_landmarks[0].landmark

        # Draw green dots on the eyes, blue dots on the mouth
        for index in LEFT_EYE + RIGHT_EYE:
            x = int(landmarks[index].x * width)
            y = int(landmarks[index].y * height)
            cv2.circle(frame, (x, y), 2, (0, 255, 0), -1)

        for index in MOUTH:
            x = int(landmarks[index].x * width)
            y = int(landmarks[index].y * height)
            cv2.circle(frame, (x, y), 2, (255, 0, 0), -1)

        cv2.putText(frame, "Face detected", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
    else:
        cv2.putText(frame, "No face found", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)

    cv2.imshow("Face Landmarks", frame)

    key = cv2.waitKey(1) & 0xFF
    if key == ord("q") or key == ord("Q") or key == 27:
        break

cap.release()
cv2.destroyAllWindows()