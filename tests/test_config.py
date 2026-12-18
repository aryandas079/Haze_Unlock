"""Settings overrides: only values inside each setting's safe range are accepted."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.hazepad_config import HazePadConfig, describe, load_config  # noqa: E402


def write(tmp_path, data):
    path = tmp_path / "hazepad_config.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data)
    return str(path)


def test_defaults_without_file(tmp_path):
    assert load_config(str(tmp_path / "missing.json")) == HazePadConfig()


def test_in_range_override_applies(tmp_path):
    config = load_config(write(tmp_path, {"identity": {"session_accept": 0.55}}))
    assert config.identity.session_accept == 0.55


def test_out_of_range_values_cannot_weaken_security(tmp_path):
    config = load_config(write(tmp_path, {"identity": {"session_accept": 0.05, "min_frames": 1},
                                          "passive": {"frame_live": 0.1},
                                          "temporal": {"min_frames": 1},
                                          "session": {"max_failures": 1000}}))
    defaults = HazePadConfig()
    assert config.identity == defaults.identity
    assert config.passive == defaults.passive
    assert config.temporal == defaults.temporal
    assert config.session == defaults.session


def test_wrong_types_and_garbage_are_ignored(tmp_path):
    assert load_config(write(tmp_path, "{not json")) == HazePadConfig()
    assert load_config(write(tmp_path, [1, 2])) == HazePadConfig()
    config = load_config(write(tmp_path, {"identity": {"session_accept": "0.9"}, "allow_legacy_provider": "no"}))
    assert config == HazePadConfig()


def test_unknown_challenge_types_dropped(tmp_path):
    config = load_config(write(tmp_path, {"challenge": {"allowed": ["smile", "say_password", "blink"]}}))
    assert config.challenge.allowed == ("smile", "blink")


def test_describe_has_no_thresholds():
    text = json.dumps(describe(HazePadConfig()))
    assert "accept" not in text and "threshold" not in text
