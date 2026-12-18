import os
import sys
import time
import cv2
import getpass

# Ensure root dir is in path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engine.face_engine import FaceEngine

from engine.enrollment import ENROLL_STEPS, TOTAL_SAMPLES, EnrollmentError, EnrollmentSession, save_enrollment

STEPS = [{"name": step.name, "target_count": step.target, "instruction": step.instruction} for step in ENROLL_STEPS]

def draw_hud(frame, face, step_info, current_samples, total_samples, liveness_ok, msg, engine=None):
    h, w = frame.shape[:2]
    # Darken overlay background for HUD text at top
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (w, 80), (20, 20, 20), -1)
    cv2.rectangle(overlay, (0, h - 40), (w, h), (20, 20, 20), -1)
    cv2.addWeighted(overlay, 0.65, frame, 0.35, 0, frame)

    # Title & Step
    step_title = f"HAZE UNLOCK ENROLLMENT: [{step_info['name']}]"
    cv2.putText(frame, step_title, (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 200), 2)
    cv2.putText(frame, step_info['instruction'], (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)

    # Progress counter
    progress_text = f"Samples: {total_samples}/{TOTAL_SAMPLES}"
    cv2.putText(frame, progress_text, (w - 180, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)

    # Status / instruction at bottom
    status_color = (0, 255, 0) if liveness_ok else (0, 0, 255)
    cv2.putText(frame, msg, (20, h - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.55, status_color, 1)

    # Face Box & 478 landmarks
    if face is not None:
        x, y, fw, fh = int(face[0]), int(face[1]), int(face[2]), int(face[3])
        box_color = (0, 255, 0) if liveness_ok else (0, 165, 255)
        cv2.rectangle(frame, (x, y), (x + fw, y + fh), box_color, 2)

        if engine is not None:
            engine.draw_landmarks_478(frame, face)
        else:
            landmarks = [(int(face[4]), int(face[5])),
                         (int(face[6]), int(face[7])),
                         (int(face[8]), int(face[9])),
                         (int(face[10]), int(face[11])),
                         (int(face[12]), int(face[13]))]
            for pt in landmarks:
                cv2.circle(frame, pt, 3, (0, 255, 255), -1)

def run_enrollment(camera_index=0):
    print("=" * 68)
    print("        HAZE UNLOCK - BIOMETRIC ENROLLMENT")
    print("                        Made by Aryan Das")
    print("          GitHub:   https://github.com/aryandas079 (@aryandas079)")
    print("          LinkedIn: https://linkedin.com/in/iam-aryandas (@iam-aryandas)")
    print("=" * 68)

    username = getpass.getuser()
    print(f"Enrolling biometric profile for Windows User: [{username}]")
    print("Initializing camera and neural models...")

    from engine.windows_auth import confirm_reenrollment
    verified, detail = confirm_reenrollment()
    if not verified:
        print(f"Windows did not confirm your identity ({detail}). Face profile unchanged.")
        return False

    engine = FaceEngine()
    engine.warm_up()
    try:
        session = EnrollmentSession(engine)
    except EnrollmentError as exc:
        print(f"Error: {exc}")
        return False
    cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(camera_index, cv2.CAP_MSMF)
    if not cap.isOpened():
        print(f"Error: Could not open camera {camera_index}")
        return False

    # Set camera resolution
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    cv2.namedWindow("Haze Unlock - Enrollment", cv2.WINDOW_AUTOSIZE)
    seq = 0

    try:
        while not session.complete:
            ret, frame = cap.read()
            captured_at = time.monotonic()
            if not ret:
                time.sleep(0.01)
                continue
            seq += 1
            try:
                update = session.feed(frame, seq, captured_at)
            except EnrollmentError as exc:
                print(f"\n{exc} Existing profile unchanged.")
                return False
            current_step = STEPS[min(update.step, len(STEPS) - 1)]
            ok = update.face is not None and not update.reason
            draw_hud(frame, update.face, current_step, session.count, update.samples, ok, update.message,
                     engine=engine)
            cv2.imshow("Haze Unlock - Enrollment", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == 27 or key == ord('q'):  # ESC or q
                print("\nEnrollment cancelled by user. Existing profile unchanged.")
                return False

        try:
            kept, report = session.finish()
        except EnrollmentError as exc:
            print(f"\n{exc} Existing profile unchanged.")
            return False
        print(f"\n{report['captured']} samples captured, {report['kept']} consistent templates kept.")
        print("Encrypting with Windows DPAPI (current user only)...")
        saved_path = save_enrollment(username, kept, report)
        print(f"Profile securely saved to: {saved_path}")

        # Final success screen
        ret, frame = cap.read()
        if ret:
            h, w = frame.shape[:2]
            cv2.rectangle(frame, (50, h//2 - 50), (w - 50, h//2 + 50), (0, 180, 0), -1)
            cv2.putText(frame, "ENROLLMENT COMPLETE!", (w//2 - 160, h//2 + 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            cv2.imshow("Haze Unlock - Enrollment", frame)
            cv2.waitKey(2000)

        return True

    finally:
        cap.release()
        cv2.destroyAllWindows()

if __name__ == "__main__":
    idx = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    run_enrollment(idx)
