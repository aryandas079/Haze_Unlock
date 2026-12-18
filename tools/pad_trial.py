"""Record physical verification trials for measuring HazePAD (no images are kept).

Each trial is one complete attempt through the same VerificationRun that Windows sign-in uses.
Only the outcome is written to a CSV file: subject label, presentation type, attack species,
final state, reason, latency, frame count, camera trust and the session's median identity and
anti-spoofing scores. Evaluate the file with ``python training/evaluate.py trials.csv`` and
propose tighter thresholds with ``python training/calibrate.py trials.csv``. The file is local
research data: keep it private and delete it when the study ends.

Examples (run from the repository root, with the enrolled profile in place):

    python tools/pad_trial.py --subject owner --presentation genuine --trials 30
    python tools/pad_trial.py --subject owner --presentation attack --species phone_replay --trials 30
    python tools/pad_trial.py --subject p02 --presentation impostor --trials 20

Anyone other than the enrolled owner must agree to take part before their attempts are recorded.
Physical results depend on the camera, lighting and the attack instruments used, so report the
setup together with the numbers, and never treat automated test results as spoof resistance.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from training.evaluate import FIELDS  # noqa: E402

PRESENTATIONS = ("genuine", "impostor", "attack")
CAMERA_STALL_S = 2.0


def run_trial(run, read_frame, trust, clock=time.monotonic, show=None) -> tuple:
    """Drive one VerificationRun to a terminal decision. Returns (decision, latency_ms, frames).

    ``read_frame`` returns a BGR frame or None; ``show`` (optional) receives (frame, decision)."""
    started = clock()
    decision = run.start()
    if not decision.terminal:
        decision = run.camera_ready(trust)
    frames = 0
    last_frame_at = started
    while not decision.terminal:
        decision = run.tick()
        if decision.terminal:
            break
        frame = read_frame()
        now = clock()
        if frame is None:
            if now - last_frame_at > CAMERA_STALL_S:
                decision = run.fail("camera_unavailable")
            continue
        last_frame_at = now
        frames += 1
        decision = run.feed(frame, frames, now)
        if show is not None:
            show(frame, decision)
    return decision, (clock() - started) * 1000.0, frames


def append_row(path: str, row: dict) -> None:
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if new:
            writer.writeheader()
        writer.writerow({key: row.get(key, "") for key in FIELDS})


def trial_row(args, trial: int, decision, latency_ms: float, frames: int, trust) -> dict:
    return {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "subject": args.subject,
        "presentation": args.presentation,
        "species": args.species if args.presentation == "attack" else "",
        "trial": trial,
        "state": decision.state.value,
        "reason": decision.reason,
        "latency_ms": round(latency_ms),
        "frames": frames,
        "camera": "" if trust is None else trust.status,
        # Session medians, for training/calibrate.py. They stay in this local file.
        "identity_median": _metric(decision, "identity_median"),
        "passive_median": _metric(decision, "passive_median"),
    }


def _metric(decision, key):
    value = (decision.metrics or {}).get(key)
    return "" if value is None else value


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Record HazePAD verification trials (outcomes only).")
    parser.add_argument("--subject", required=True, help="a label such as owner or p02, never a real name")
    parser.add_argument("--presentation", required=True, choices=PRESENTATIONS)
    parser.add_argument("--species", default="", help="attack instrument, for example print or phone_replay")
    parser.add_argument("--trials", type=int, default=10)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--out", default="trials.csv")
    parser.add_argument("--no-window", action="store_true", help="do not show the camera preview")
    args = parser.parse_args(argv)
    if args.presentation == "attack" and not args.species.strip():
        parser.error("--species is required for attack trials")
    if args.trials < 1:
        parser.error("--trials must be at least 1")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.subject != "owner":
        answer = input(f"Has participant '{args.subject}' agreed to take part in this test? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Nothing recorded. Ask for consent first.")
            return 1

    import cv2
    from engine.antispoof.camera_integrity import CameraIntegrityMonitor
    from engine.face_engine import FaceEngine
    from engine.storage import load_profile
    from engine.verification import VerificationRun

    profile = load_profile()
    if not profile:
        print("Set up a face profile first.")
        return 1
    engine = FaceEngine()
    engine.warm_up()
    monitor = CameraIntegrityMonitor()

    def show(frame, decision):
        if args.no_window:
            return
        preview = frame.copy()
        cv2.putText(preview, decision.prompt or decision.status, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                    (255, 255, 255), 2, cv2.LINE_AA)
        cv2.imshow("HazePAD trial", preview)
        cv2.waitKey(1)

    try:
        for trial in range(1, args.trials + 1):
            input(f"Trial {trial}/{args.trials}: get ready, then press Enter (Ctrl+C stops). ")
            capture = cv2.VideoCapture(args.camera, cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
            try:
                trust = monitor.check(args.camera)

                def read_frame():
                    ok, frame = capture.read()
                    return frame if ok else None

                run = VerificationRun(engine, profile)
                decision, latency, frames = run_trial(run, read_frame, trust, show=show)
            finally:
                capture.release()
            append_row(args.out, trial_row(args, trial, decision, latency, frames, trust))
            print(f"  {decision.state.value:<12} {decision.reason:<32} {latency:6.0f} ms  {frames} frames")
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        engine.close()
        if not args.no_window:
            cv2.destroyAllWindows()
    print(f"Results appended to {args.out}. Evaluate with: python training/evaluate.py {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
