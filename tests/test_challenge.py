"""Challenge-response: unpredictable, expiring, bound to the session and the face track."""
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.antispoof.challenge import PROMPTS, ChallengeVerifier  # noqa: E402
from engine.hazepad_config import CHALLENGE_TYPES, HazePadConfig  # noqa: E402
from hazepad_fakes import Stream  # noqa: E402

CFG = HazePadConfig().challenge


def issue(verifier, kind_rng=None, now=10.0, nonrigid=0, blinks=0):
    s = Stream()
    recent = [s.obs() for _ in range(5)]
    return verifier.issue("session-A", 3, recent, now, blinks, nonrigid), s


def test_every_allowed_challenge_has_a_prompt():
    for kind in CFG.allowed:
        assert kind in PROMPTS and PROMPTS[kind]
    for kind in CHALLENGE_TYPES:
        assert kind in PROMPTS


def test_challenges_are_drawn_from_the_allowed_set_and_vary():
    verifier = ChallengeVerifier(CFG)
    kinds = Counter(issue(verifier)[0].kind for _ in range(200))
    assert set(kinds) <= set(CFG.allowed)
    assert len(kinds) >= 3


def test_retry_never_repeats_the_previous_challenge():
    verifier = ChallengeVerifier(CFG)
    s = Stream()
    for _ in range(50):
        challenge = verifier.issue("s", 0, [s.obs()], 0.0, 0, 0, previous="smile")
        assert challenge.kind != "smile"


def test_challenge_is_bound_to_session_and_track():
    verifier = ChallengeVerifier(CFG)
    challenge, s = issue(verifier)
    assert verifier.update(challenge, s.obs(), "session-B", 3, 0, 0, 10.1) == "failed"
    challenge, s = issue(verifier)
    assert verifier.update(challenge, s.obs(), "session-A", 4, 0, 0, 10.1) == "failed"


def test_challenge_expires():
    verifier = ChallengeVerifier(CFG)
    challenge, s = issue(verifier)
    late = 10.0 + CFG.validity_ms / 1000.0 + 0.01
    assert verifier.update(challenge, s.obs(), "session-A", 3, 0, 0, late) == "expired"


def test_blink_challenge_needs_new_blinks():
    class Rng:
        def choice(self, options):
            return "blink"
    verifier = ChallengeVerifier(CFG, rng=Rng())
    challenge, s = issue(verifier, blinks=4)
    assert verifier.update(challenge, s.obs(), "session-A", 3, 4, 0, 10.1) == "pending"
    result = "pending"
    for t in (10.2, 10.3, 10.4):
        result = verifier.update(challenge, s.obs(), "session-A", 3, 6, 0, t)
    assert result == "passed"


def test_unusable_frames_reset_hold():
    class Rng:
        def choice(self, options):
            return "smile"
    verifier = ChallengeVerifier(CFG, rng=Rng())
    challenge, s = issue(verifier)
    smile = {"mouthSmileLeft": 0.8, "mouthSmileRight": 0.8}
    verifier.update(challenge, s.obs(blendshapes=smile), "session-A", 3, 0, 0, 10.1)
    verifier.update(challenge, s.obs(quality_ok=False), "session-A", 3, 0, 0, 10.2)
    assert challenge.held == 0
    assert np.isfinite(challenge.progress)
