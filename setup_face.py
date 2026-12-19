import os
import sys

# Disable OpenCV OBSENSOR probe
os.environ["OPENCV_VIDEOIO_ENABLE_OBSENSOR"] = "0"
os.environ["OPENCV_VIDEOIO_PRIORITY_OBSENSOR"] = "0"
os.environ["OPENCV_VIDEOIO_PRIORITY_MSMF"] = "0"
os.environ["OPENCV_LOG_LEVEL"] = "ERROR"

import time
import getpass
import cv2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engine.face_engine import FaceEngine
from engine.storage import load_profile, load_credentials

from engine.enrollment import ENROLL_STEPS, TOTAL_SAMPLES, EnrollmentError, EnrollmentSession, save_enrollment

_STEP_COLORS = {"straight": (0, 255, 120), "left": (0, 220, 255), "right": (0, 220, 255), "up": (255, 200, 0),
                "down": (255, 200, 0), "smile": (0, 255, 180), "neutral": (180, 255, 100)}
# Kept for callers that read the step list (Desktop UI, tests); the source of truth is engine/enrollment.py.
STEPS = [{"name": step.name, "target": step.target, "instruction": step.instruction,
          "color": _STEP_COLORS[step.key], "key": step.key} for step in ENROLL_STEPS]

def print_header():
    print("=" * 68)
    print("        HAZE UNLOCK - ONE-TIME BIOMETRIC ENROLLMENT")
    print("                        Made by Aryan Das")
    print("          GitHub:   https://github.com/aryandas079 (@aryandas079)")
    print("          LinkedIn: https://linkedin.com/in/iam-aryandas (@iam-aryandas)")
    print("   Enrolls your face once; works automatically on the lock screen!")
    print("=" * 68)

def draw_hud(frame, face, step_info, current_in_step, total_samples, total_needed=TOTAL_SAMPLES, engine=None,
             hint=None):
    h, w = frame.shape[:2]

    # Semi-transparent dark header banner
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (w, 85), (20, 20, 20), -1)
    cv2.rectangle(overlay, (0, h - 45), (w, h), (20, 20, 20), -1)
    cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)

    # Title & Step
    step_name = step_info["name"]
    instruction = step_info["instruction"]
    color = step_info["color"]

    cv2.putText(frame, f"STEP: {step_name}", (20, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.75, color, 2)
    cv2.putText(frame, instruction, (20, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)

    # Progress counter
    progress_text = f"Samples: {total_samples}/{total_needed}"
    cv2.putText(frame, progress_text, (w - 180, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (0, 255, 255), 2)

    # Draw 478 MediaPipe dense landmarks & face bounding box
    if face is not None:
        x, y, fw, fh = int(face[0]), int(face[1]), int(face[2]), int(face[3])
        cv2.rectangle(frame, (x, y), (x + fw, y + fh), (0, 255, 120), 2)

        if engine is not None:
            lm, _, _ = engine.get_face_landmarks_478(frame)
            if lm is not None and len(lm) >= 468:
                engine.draw_dense_3d_depth_grid(frame, lm, face)
            else:
                engine.draw_landmarks_478(frame, face)
        else:
            landmarks = [
                (int(face[4]), int(face[5])),
                (int(face[6]), int(face[7])),
                (int(face[8]), int(face[9])),
                (int(face[10]), int(face[11])),
                (int(face[12]), int(face[13]))
            ]
            for pt in landmarks:
                cv2.circle(frame, pt, 3, (0, 255, 255), -1)

        cv2.putText(frame, hint or "Face aligned. Hold still...", (20, h - 16),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 120), 1)
    else:
        cv2.putText(frame, "Align your face in the camera view...", (20, h - 16),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 165, 255), 1)

def _warm_up(cap, frames=15):
    """Read a few frames so auto-exposure settles; return the last good frame or None."""
    frame = None
    for _ in range(frames):
        ok, f = cap.read()
        if ok:
            frame = f
    return frame


def _try_open(index, api, tuned):
    """Open one backend. Tuned mode asks for MJPG at 640x480 with a 1-frame buffer."""
    cap = cv2.VideoCapture(index, api)
    if not cap.isOpened():
        cap.release()
        return None, None
    if tuned:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap, _warm_up(cap)


def open_camera(index=0):
    """DirectShow first, then Media Foundation, the same order as Desktop\\camera.py.

    Tries MJPG 640x480 with a 1-frame buffer, then the plain settings if those frames are
    dark. If no attempt is bright, the first opened camera is returned so that the
    "Camera warming up" message can show.
    """
    first_open = None
    for api in (cv2.CAP_DSHOW, cv2.CAP_MSMF):
        for tuned in (True, False):
            cap, frame = _try_open(index, api, tuned)
            if cap is None:
                break  # this backend cannot open the camera; try the next one
            if frame is not None and float(frame.mean()) >= 8:
                if first_open is not None:
                    first_open.release()
                return cap
            if first_open is None:
                first_open = cap
            else:
                cap.release()
    return first_open


def main():
    print_header()
    username = getpass.getuser()
    print(f"[*] Target Windows User: [{username}]")

    existing_profile = load_profile()
    enroll_needed = True
    if existing_profile and len(existing_profile.get("embeddings", [])) >= 5:
        print(f"\n[+] Verified face profile already exists for user [{existing_profile.get('username', username)}] with {len(existing_profile['embeddings'])} biometric samples.")
        re_enroll = input("    Do you want to re-enroll your face? [y/N]: ").strip().lower()
        if re_enroll != 'y':
            print("[+] Keeping existing biometric profile.")
            enroll_needed = False

    if enroll_needed:
        from engine.windows_auth import confirm_reenrollment, reenrollment_requires_verification
        if reenrollment_requires_verification():
            print("[*] Windows will ask you to confirm it's you before the face profile is replaced...")
        verified, detail = confirm_reenrollment()
        if not verified:
            print(f"[!] Windows did not confirm your identity ({detail}). Your face profile was not changed.")
            return 1

        print("[*] Loading and verifying models (YuNet, SFace, MediaPipe, MiniFASNet)...")
        engine = FaceEngine()
        engine.warm_up()
        try:
            session = EnrollmentSession(engine)
        except EnrollmentError as exc:
            print(f"[!] ERROR: {exc}")
            return 1

        print("[*] Opening camera...")
        cap = open_camera(0)
        if cap is None:
            print("[!] ERROR: Could not access webcam. Make sure no other app is using it.")
            return 1

        window_title = "Haze Unlock - Face Setup"
        cv2.namedWindow(window_title, cv2.WINDOW_AUTOSIZE)

        print("\n[+] Camera preview opened! Please look at the window:")
        print("    Follow the on-screen instructions across 7 verified actions.")
        print("    Your old profile stays in place unless the whole enrolment succeeds.")

        seq = 0
        try:
            while not session.complete:
                ret, frame = cap.read()
                captured_at = time.monotonic()
                if not ret:
                    time.sleep(0.01)
                    continue

                # A dark frame means the camera is still warming up; say so instead of "Align your face".
                if float(frame.mean()) < 8:
                    cv2.putText(frame, "Camera warming up...", (20, 40),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
                    cv2.imshow(window_title, frame)
                    if cv2.waitKey(1) & 0xFF in (27, ord('q')):
                        print("\n[!] Setup cancelled by user. Existing profile unchanged.")
                        return 1
                    continue

                seq += 1
                try:
                    update = session.feed(frame, seq, captured_at)
                except EnrollmentError as exc:
                    print(f"\n[!] {exc} Existing profile unchanged.")
                    return 1
                step_info = STEPS[min(update.step, len(STEPS) - 1)]
                draw_hud(frame, update.face, step_info, session.count, update.samples, engine=engine,
                         hint=update.message)
                cv2.imshow(window_title, frame)

                key = cv2.waitKey(1) & 0xFF
                if key == 27 or key == ord('q'):
                    print("\n[!] Setup cancelled by user. Existing profile unchanged.")
                    return 1

            try:
                kept, report = session.finish()
            except EnrollmentError as exc:
                print(f"\n[!] {exc} Existing profile unchanged.")
                return 1
            print(f"\n[+] {report['captured']} samples captured; {report['kept']} consistent templates kept "
                  f"({report.get('outliers', 0)} outliers, {report.get('duplicates', 0)} duplicates removed).")
            print("[*] Encrypting profile with Windows DPAPI (current user only)...")
            saved_path = save_enrollment(username, kept, report)
            print(f"[+] Biometric profile saved to: {saved_path}")

            # Show success screen
            for _ in range(30):
                ret, frame = cap.read()
                if ret:
                    h, w = frame.shape[:2]
                    cv2.rectangle(frame, (40, h//2 - 50), (w - 40, h//2 + 50), (0, 180, 0), -1)
                    cv2.putText(frame, "SETUP COMPLETE!", (w//2 - 140, h//2 + 8),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
                    cv2.imshow(window_title, frame)
                    if cv2.waitKey(30) & 0xFF == 27:
                        break

        finally:
            cap.release()
            cv2.destroyAllWindows()

    # ── Windows Hello PIN for automatic lock screen unlock ───────────
    print("\n" + "=" * 68)
    print("            WINDOWS HELLO PIN CONFIGURATION (REQUIRED)")
    print("  To automatically enter your PIN and unlock your workstation when")
    print("  your face matches, please enter your Windows Hello PIN once.")
    print("  Your PIN is encrypted locally with Windows DPAPI (your account only).")
    print("=" * 68)

    creds = load_credentials()
    if creds and creds.get("pin"):
        print(f"\n[+] Saved Windows Hello PIN already configured for [{creds.get('username', username)}].")
        change_pin = input("    Do you want to re-enter/change your saved PIN? [y/N]: ").strip().lower()
        if change_pin == 'y':
            try:
                from save_pin import main as save_pin_main
                save_pin_main()
            except Exception as e:
                print(f"[*] Note: {e}")
        else:
            print("[+] Keeping existing encrypted Windows Hello PIN.")
    else:
        try:
            from save_pin import main as save_pin_main
            save_pin_main()
        except Exception as e:
            print(f"[*] Note: {e}")

    # ── Self-test validation ──────────────────────────────────────────
    print("\n[*] Running instant self-test validation...")
    test_profile = load_profile()
    if not test_profile or len(test_profile.get("embeddings", [])) == 0:
        print("[!] ERROR: Profile verification failed.")
        return 1

    print(f"[+] Loaded verified profile with {len(test_profile['embeddings'])} embeddings.")
    creds = load_credentials()
    if creds and creds.get("pin"):
        print(f"[+] Verified Windows Hello PIN protection for user [{creds.get('username', username)}].")

    return 0

if __name__ == "__main__":
    sys.exit(main())
