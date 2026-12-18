"""Propose tighter HazePAD thresholds from your own recorded trials.

The defaults in engine/hazepad_config.py are conservative engineering values, not calibrated
measurements. This script reads the CSV written by tools/pad_trial.py and looks at the
session-level medians recorded for each attempt:

* identity_median of genuine attempts against zero-effort impostor attempts, for
  ``identity.session_accept``;
* passive_median of genuine attempts against attack attempts, for
  ``passive.session_live_median``.

For each threshold it proposes the smallest value that keeps every recorded impostor (or
attack) below it with a safety margin, never lower than the shipped default and never above
the setting's ceiling. It then reports what that value would cost in genuine rejections.

It only ever tightens. The config loader also refuses values outside each setting's safe range,
so a proposal can never weaken security. Medians are a simplification of the full decision
(temporal evidence, screen cues and challenges also apply), so always re-run the trials with the
new values and check them with training/evaluate.py before relying on them.

    python training/calibrate.py trials.csv            # print the proposal
    python training/calibrate.py trials.csv --write    # merge it into data/hazepad_config.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import fields

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.hazepad_config import CONFIG_FILE, HazePadConfig  # noqa: E402
from training.evaluate import load, wilson  # noqa: E402

MARGIN = 0.02


def _bounds(section, name):
    for item in fields(section):
        if item.name == name:
            return getattr(section, name), item.metadata["floor"], item.metadata["ceiling"]
    raise KeyError(name)


def _values(rows, presentation, column):
    out = []
    for row in rows:
        if row["presentation"] != presentation:
            continue
        try:
            out.append(float(row.get(column) or ""))
        except ValueError:
            continue
    return out


def propose(positives: list[float], negatives: list[float], default: float, ceiling: float) -> dict:
    """Smallest threshold above every negative (plus margin), clipped to [default, ceiling]."""
    if not positives or not negatives:
        return {"threshold": default, "changed": False, "enough_data": False,
                "genuine": len(positives), "negatives": len(negatives)}
    wanted = max(negatives) + MARGIN
    threshold = round(min(ceiling, max(default, wanted)), 3)
    rejected = sum(v < threshold for v in positives)
    accepted = sum(v >= threshold for v in negatives)
    return {
        "threshold": threshold,
        "changed": threshold > default,
        "enough_data": True,
        "separable": wanted <= ceiling,
        "genuine": len(positives),
        "negatives": len(negatives),
        "genuine_rejected": rejected,
        "genuine_reject_ci95": list(wilson(rejected, len(positives))),
        "negatives_accepted": accepted,
        # With zero recorded errors the true rate can still be up to this bound (95%).
        "negative_accept_ci95": list(wilson(accepted, len(negatives))),
    }


def calibrate(rows, config: HazePadConfig | None = None) -> dict:
    config = config or HazePadConfig()
    id_default, _, id_ceiling = _bounds(config.identity, "session_accept")
    pad_default, _, pad_ceiling = _bounds(config.passive, "session_live_median")
    identity = propose(_values(rows, "genuine", "identity_median"), _values(rows, "impostor", "identity_median"),
                       id_default, id_ceiling)
    passive = propose(_values(rows, "genuine", "passive_median"), _values(rows, "attack", "passive_median"),
                      pad_default, pad_ceiling)
    overrides = {}
    if identity["changed"]:
        overrides["identity"] = {"session_accept": identity["threshold"]}
    if passive["changed"]:
        overrides["passive"] = {"session_live_median": passive["threshold"]}
    return {"identity.session_accept": identity, "passive.session_live_median": passive, "overrides": overrides}


def merge_into(path: str, overrides: dict) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            current = json.load(handle)
        if not isinstance(current, dict):
            current = {}
    except FileNotFoundError:
        current = {}
    for section, values in overrides.items():
        target = current.setdefault(section, {})
        if not isinstance(target, dict):
            target = current[section] = {}
        for key, value in values.items():
            # Never loosen a value the user already tightened further.
            existing = target.get(key)
            target[key] = max(value, existing) if isinstance(existing, (int, float)) else value
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(current, handle, indent=2)
    os.replace(tmp, path)
    return current


def _describe(name: str, result: dict) -> str:
    if not result["enough_data"]:
        return f"{name}: not enough data ({result['genuine']} genuine, {result['negatives']} comparison attempts); keeping {result['threshold']}"
    lines = [f"{name}: {result['threshold']}" + (" (tightened)" if result["changed"] else " (default kept)")]
    if not result["separable"]:
        lines.append("  Some comparison attempts scored above the safe ceiling: these cannot be separated by this "
                     "threshold alone. Rely on the other layers and report them.")
    low, high = result["genuine_reject_ci95"]
    lines.append(f"  genuine attempts below it: {result['genuine_rejected']}/{result['genuine']} "
                 f"(95% CI {100 * low:.1f}-{100 * high:.1f}%)")
    low, high = result["negative_accept_ci95"]
    lines.append(f"  comparison attempts at or above it: {result['negatives_accepted']}/{result['negatives']} "
                 f"(95% CI up to {100 * high:.1f}%)")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Propose tighter HazePAD thresholds from recorded trials.")
    parser.add_argument("trials")
    parser.add_argument("--write", action="store_true", help=f"merge the proposal into {CONFIG_FILE}")
    args = parser.parse_args(argv)
    try:
        result = calibrate(load(args.trials))
    except (OSError, ValueError) as exc:
        print(f"Cannot calibrate: {exc}", file=sys.stderr)
        return 2
    print(_describe("identity.session_accept (genuine vs impostor)", result["identity.session_accept"]))
    print(_describe("passive.session_live_median (genuine vs attack)", result["passive.session_live_median"]))
    if not result["overrides"]:
        print("No change proposed.")
        return 0
    print("Proposed overrides:", json.dumps(result["overrides"]))
    if args.write:
        merge_into(CONFIG_FILE, result["overrides"])
        print(f"Written to {CONFIG_FILE}. Restart the face service, then re-run the trials to confirm.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
