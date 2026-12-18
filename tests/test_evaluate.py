"""Metric arithmetic for training/evaluate.py and the trial recorder in tools/pad_trial.py."""
import csv
from types import SimpleNamespace

import pytest

from engine.decision_engine import Decision, State
from tools import pad_trial
from training import evaluate


def test_wilson_matches_reference_values():
    low, high = evaluate.wilson(5, 100)
    assert low == pytest.approx(0.02155, abs=1e-4) and high == pytest.approx(0.11175, abs=1e-4)
    low, high = evaluate.wilson(0, 100)
    assert low == 0.0 and high == pytest.approx(3.8415 / 103.8415, abs=1e-4)  # never "0 %" with zero errors
    assert evaluate.wilson(0, 0) == (0.0, 1.0)
    low, high = evaluate.wilson(20, 20)
    assert high == 1.0 and 0.8 < low < 0.85


def rows(*specs):
    out = []
    for presentation, species, state, reason, subject in specs:
        out.append({"presentation": presentation, "species": species, "state": state, "reason": reason,
                    "subject": subject, "latency_ms": "900" if state == "VERIFIED" else ""})
    return out


def test_evaluate_counts_only_verified_as_accept_and_reports_worst_species():
    data = rows(
        ("genuine", "", "VERIFIED", "", "owner"),
        ("genuine", "", "VERIFIED", "", "owner"),
        ("genuine", "", "TIMEOUT", "no_face", "owner"),
        ("genuine", "", "REJECTED", "presentation_attack:screen", "owner"),
        ("impostor", "", "REJECTED", "identity_mismatch", "p02"),
        ("impostor", "", "ERROR", "camera_unavailable", "p02"),
        ("attack", "print", "REJECTED", "presentation_attack:passive", "owner"),
        ("attack", "print", "INCONCLUSIVE", "liveness_not_confirmed", "owner"),
        ("attack", "phone_replay", "VERIFIED", "", "owner"),
        ("attack", "phone_replay", "REJECTED", "presentation_attack:screen", "owner"),
    )
    result = evaluate.evaluate(data)
    assert result["apcer_by_species"]["print"]["rate"] == 0.0
    assert result["apcer_by_species"]["phone_replay"]["rate"] == 0.5
    assert result["apcer_worst"]["species"] == "phone_replay"
    assert result["bpcer"]["errors"] == 1 and result["bpcer"]["attempts"] == 4
    assert result["genuine_reject_rate"]["errors"] == 2          # the timeout counts against convenience
    assert result["fmr"]["errors"] == 0 and result["fmr"]["attempts"] == 2
    assert result["acer"] == pytest.approx((0.5 + 0.25) / 2)
    assert result["genuine_latency_ms"]["median"] == 900
    assert result["subjects"] == 2
    text = evaluate.report(result)
    assert "phone_replay" in text and "95% CI" in text


def test_load_validates_rows(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("subject,presentation,species,state\nowner,attack,,REJECTED\n", encoding="utf-8")
    with pytest.raises(ValueError, match="species"):
        evaluate.load(str(path))
    path.write_text("subject,presentation,species,state\nowner,selfie,,VERIFIED\n", encoding="utf-8")
    with pytest.raises(ValueError, match="presentation"):
        evaluate.load(str(path))


class ScriptedRun:
    """Stands in for VerificationRun: verifies after three frames."""
    def __init__(self, verify_after=3):
        self.verify_after = verify_after
        self.frames = 0
        self.d = Decision(State.IDLE, "", "Ready", None, {})

    def start(self):
        self.d = Decision(State.CAMERA_INITIALIZING, "", "", None, {})
        return self.d

    def camera_ready(self, trust):
        self.d = Decision(State.FACE_SEARCHING, "", "", None, {})
        return self.d

    def tick(self):
        return self.d

    def fail(self, reason):
        self.d = Decision(State.ERROR, reason, "", None, {})
        return self.d

    def feed(self, frame, seq, captured_at):
        self.frames += 1
        if self.frames >= self.verify_after:
            self.d = Decision(State.VERIFIED, "identity_and_liveness", "Face verified", None, {})
        return self.d


def test_run_trial_and_csv_round_trip(tmp_path):
    clock = iter(x * 0.1 for x in range(1000))
    decision, latency, frames = pad_trial.run_trial(ScriptedRun(), lambda: object(), None, clock=lambda: next(clock))
    assert decision.state is State.VERIFIED and frames == 3 and latency > 0

    args = SimpleNamespace(subject="owner", presentation="genuine", species="")
    out = tmp_path / "trials.csv"
    pad_trial.append_row(str(out), pad_trial.trial_row(args, 1, decision, latency, frames, None))
    pad_trial.append_row(str(out), pad_trial.trial_row(args, 2, decision, latency, frames, SimpleNamespace(status="trusted")))
    with open(out, newline="", encoding="utf-8") as handle:
        recorded = list(csv.DictReader(handle))
    assert [r["trial"] for r in recorded] == ["1", "2"] and recorded[1]["camera"] == "trusted"
    assert evaluate.evaluate(evaluate.load(str(out)))["genuine_reject_rate"]["errors"] == 0


def test_run_trial_fails_closed_when_the_camera_stalls():
    times = iter([0.0] + [x * 0.5 for x in range(1, 100)])
    decision, _, frames = pad_trial.run_trial(ScriptedRun(), lambda: None, None, clock=lambda: next(times))
    assert decision.state is State.ERROR and decision.reason == "camera_unavailable" and frames == 0


def test_trial_arguments_require_species_for_attacks():
    with pytest.raises(SystemExit):
        pad_trial.parse_args(["--subject", "owner", "--presentation", "attack"])
    args = pad_trial.parse_args(["--subject", "owner", "--presentation", "attack", "--species", "print"])
    assert args.species == "print" and args.trials == 10


def scored(presentation, identity, passive, species=""):
    return {"presentation": presentation, "species": species or ("print" if presentation == "attack" else ""),
            "state": "REJECTED", "reason": "", "subject": "s", "identity_median": str(identity),
            "passive_median": "" if passive is None else str(passive)}


def test_calibrate_only_tightens_and_respects_ceilings(tmp_path):
    from engine.hazepad_config import HazePadConfig, load_config
    from training import calibrate
    data = [scored("genuine", 0.72, 0.95), scored("genuine", 0.66, 0.91), scored("genuine", 0.58, 0.88),
            scored("impostor", 0.31, 0.9), scored("impostor", 0.57, 0.93),
            scored("attack", 0.70, 0.84), scored("attack", 0.69, None)]
    result = calibrate.calibrate(data)
    identity = result["identity.session_accept"]
    assert identity["threshold"] == 0.59 and identity["changed"]           # just above the best impostor
    assert identity["genuine_rejected"] == 1 and identity["negatives_accepted"] == 0
    assert identity["negative_accept_ci95"][1] > 0.5                       # 2 impostors prove very little
    passive = result["passive.session_live_median"]
    assert passive["threshold"] == 0.86 and passive["negatives"] == 1     # attempts without a median are skipped

    # Weak separation never lowers a default, and a proposal past the ceiling is clipped and flagged.
    low = calibrate.calibrate([scored("genuine", 0.9, 0.99), scored("impostor", 0.1, 0.1)])
    assert low["overrides"] == {}
    high = calibrate.propose([0.99], [0.98], default=0.80, ceiling=0.99)
    assert high["threshold"] == 0.99 and not high["separable"]

    # Written overrides load through the bounded config loader and never loosen an existing value.
    path = tmp_path / "data" / "hazepad_config.json"
    path.parent.mkdir()
    path.write_text('{"identity": {"session_accept": 0.62}}', encoding="utf-8")
    merged = calibrate.merge_into(str(path), result["overrides"])
    assert merged["identity"]["session_accept"] == 0.62 and merged["passive"]["session_live_median"] == 0.86
    config = load_config(str(path))
    assert config.identity.session_accept == 0.62 and config.passive.session_live_median == 0.86
    assert HazePadConfig().identity.session_accept == 0.50


def test_trial_row_records_session_medians():
    args = SimpleNamespace(subject="owner", presentation="genuine", species="")
    decision = Decision(State.VERIFIED, "passive_and_temporal", "Face verified", None,
                        {"identity_median": 0.71, "passive_median": 0.97})
    row = pad_trial.trial_row(args, 1, decision, 812.4, 14, None)
    assert row["identity_median"] == 0.71 and row["passive_median"] == 0.97 and row["latency_ms"] == 812
    empty = pad_trial.trial_row(args, 2, Decision(State.TIMEOUT, "no_face", "", None, {}), 3500, 0, None)
    assert empty["identity_median"] == "" and empty["passive_median"] == ""
