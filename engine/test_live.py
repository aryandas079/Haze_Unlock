"""Live HazePAD test HUD: runs the same VerificationRun as Windows sign-in, repeatedly.

This is a diagnostic. It never unlocks anything, and it shows decision states and the
evidence behind them, not percentages: raw similarity is not a probability, and no
single score decides an attempt.
"""
import os
import sys
import time

os.environ["OPENCV_VIDEOIO_PRIORITY_OBSENSOR"] = "0"
os.environ["OPENCV_LOG_LEVEL"] = "ERROR"
import cv2

# Ensure root dir is in path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engine.antispoof.camera_integrity import CameraIntegrityMonitor
from engine.decision_engine import State
from engine.face_engine import FaceEngine
from engine.storage import load_profile
from engine.verification import VerificationRun

COLORS = {
    State.VERIFIED: (0, 255, 0),
    State.REJECTED: (0, 0, 255),
    State.INCONCLUSIVE: (0, 140, 255),
    State.TIMEOUT: (180, 180, 180),
    State.ERROR: (0, 0, 255),
    State.CHALLENGE_REQUIRED: (0, 215, 255),
    State.CHALLENGE_VERIFYING: (0, 215, 255),
}


def _evidence_line(metrics):
    parts = [f"frames {metrics.get('usable_frames', 0)}"]
    if metrics.get("identity_frames"):
        parts.append(f"identity frames {metrics['identity_frames']}")
    if metrics.get("passive_frames"):
        parts.append(f"PAD frames {metrics['passive_frames']}")
    cues = [name for name in ("blink", "nonrigid") if metrics.get(name)]
    parts.append("natural cue: " + (", ".join(cues) if cues else ("yes" if metrics.get("natural_cue") else "not yet")))
    if metrics.get("needs_challenge"):
        parts.append("uncertain: " + ", ".join(metrics["needs_challenge"]))
    return " | ".join(parts)


def run_live_test(camera_index=0):
    print("=" * 68)
    print("       HAZE UNLOCK - LIVE BIOMETRIC TEST HUD (HazePAD)")
    print("                        Made by Aryan Das")
    print("          GitHub:   https://github.com/aryandas079 (@aryandas079)")
    print("          LinkedIn: https://linkedin.com/in/iam-aryandas (@iam-aryandas)")
    print("=" * 68)

    profile = load_profile()
    if not profile:
        print("[!] No enrolled face profile found.")
        print("    Please run enrollment first: python enrollment/enroll.py")
        return

    print(f"Loaded {profile['count']} enrolled templates for user: [{profile['username']}]")
    print("Starting camera feed... Press 'q' or ESC to exit.")

    engine = FaceEngine()
    engine.warm_up()
    trust = CameraIntegrityMonitor().check(camera_index)
    print(f"Camera integrity: {trust.status} ({trust.name or 'unknown device'}{', ' + trust.reason if trust.reason else ''})")
    cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(camera_index, cv2.CAP_MSMF)
    if not cap.isOpened():
        print(f"Error: Could not open camera {camera_index}")
        return

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    cv2.namedWindow("Haze Unlock - Live Test", cv2.WINDOW_AUTOSIZE)

    prev_time = time.time()
    fps = 0.0
    seq = 0
    run = None
    result = None
    result_until = 0.0

    try:
        while True:
            ret, frame = cap.read()
            captured_at = time.monotonic()
            if not ret:
                continue
            seq += 1
            start_proc = time.perf_counter()

            if run is None and captured_at >= result_until:
                run = VerificationRun(engine, profile)
                decision = run.start()
                if not decision.terminal:
                    run.camera_ready(trust)
                result = None
            if run is not None:
                decision = run.tick()
                if not decision.terminal:
                    decision = run.feed(frame, seq, captured_at)
                if decision.terminal:
                    result = decision
                    result_until = captured_at + 2.5
                    print(f"{decision.state.value}: {decision.reason} "
                          f"({decision.metrics.get('elapsed_ms', 0):.0f} ms, {_evidence_line(decision.metrics)})")
                    run_face = run.last_observation.face if run.last_observation is not None else None
                    run = None
                else:
                    run_face = run.last_observation.face if run.last_observation is not None else None
            else:
                decision = result
                run_face = None

            status_text = decision.prompt or decision.status
            status_color = COLORS.get(decision.state, (0, 215, 255))
            detail = f"{decision.state.value}" + (f" ({decision.reason})" if decision.reason else "")
            evidence = _evidence_line(decision.metrics)

            if run_face is not None:
                x, y, fw, fh = int(run_face[0]), int(run_face[1]), int(run_face[2]), int(run_face[3])
                cv2.rectangle(frame, (x, y), (x + fw, y + fh), status_color, 2)
                # Visual only: the dense mesh is drawn for display and plays no part in the decision.
                landmarks, _, _ = engine.get_face_landmarks_478(frame)
                if landmarks is not None and len(landmarks) >= 468:
                    engine.draw_dense_3d_depth_grid(frame, landmarks, run_face)
                else:
                    engine.draw_landmarks_478(frame, run_face)

            proc_ms = (time.perf_counter() - start_proc) * 1000

            now = time.time()
            fps = 0.9 * fps + 0.1 * (1.0 / max(1e-5, now - prev_time))
            prev_time = now

            h, w = frame.shape[:2]
            overlay = frame.copy()
            cv2.rectangle(overlay, (0, 0), (w, 82), (25, 25, 25), -1)
            cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)

            cv2.putText(frame, status_text, (20, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.72, status_color, 2)
            cv2.putText(frame, detail, (20, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (220, 220, 220), 1)
            cv2.putText(frame, evidence[:96], (20, 72), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (200, 200, 200), 1)

            perf_text = f"{proc_ms:.1f}ms | {fps:.1f} FPS"
            cv2.putText(frame, perf_text, (w - 170, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 1)

            cv2.imshow("Haze Unlock - Live Test", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == 27 or key == ord('q'):
                break

    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    idx = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    run_live_test(idx)
