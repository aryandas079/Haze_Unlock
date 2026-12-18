"""Turn recorded verification trials into error rates with 95% confidence intervals.

Input is the CSV written by tools/pad_trial.py (one row per attempt, no images):

    time,subject,presentation,species,trial,state,reason,latency_ms,frames,camera,identity_median,passive_median

* presentation is ``genuine`` (the enrolled person, live), ``impostor`` (a different live person,
  zero effort) or ``attack`` (a presentation attack instrument showing the enrolled person).
* species names the attack instrument (print, phone_replay, monitor_replay, tablet, cutout, mask,
  deepfake, virtual_camera...). It is empty for genuine and impostor rows.
* state is the final HazePAD state. Only ``VERIFIED`` counts as an accept. Every other state,
  including TIMEOUT and ERROR, is a reject: missing evidence never counts as a pass.

Reported, at the system level (identity and HazePAD together, as Windows would see it):

* APCER per species: share of attack attempts of that species that were VERIFIED.
  The headline APCER is the worst species, as ISO/IEC 30107-3 recommends.
* BPCER: share of genuine attempts rejected as a presentation attack.
* Genuine reject rate: share of genuine attempts not VERIFIED for any reason (attack suspicion,
  no face, timeout, camera error), so the convenience cost is visible.
* FMR: share of zero-effort impostor attempts that were VERIFIED.
* ACER = (APCER + BPCER) / 2, reported only because it is common in papers. ISO/IEC 30107-3
  discourages it, so read APCER and BPCER separately.

Every rate comes with a Wilson score interval. With zero errors the interval still has an upper
bound (about 3/n), so 0 failures in 20 attempts does not mean "0 %". Attempts by one subject are
correlated, so also look at the per-subject breakdown before trusting a small study.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict

Z95 = 1.959963984540054
ATTACK_REASONS = ("presentation_attack", "virtual_camera", "camera_integrity")
FIELDS = ("time", "subject", "presentation", "species", "trial", "state", "reason", "latency_ms", "frames", "camera",
          "identity_median", "passive_median")


def wilson(errors: int, total: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion. (0, 1) when there is no data."""
    if total <= 0:
        return 0.0, 1.0
    p = errors / total
    z2 = z * z
    denominator = 1.0 + z2 / total
    centre = (p + z2 / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z2 / (4 * total * total)) / denominator
    low = 0.0 if errors == 0 else max(0.0, centre - half)
    high = 1.0 if errors == total else min(1.0, centre + half)
    return low, high


def rate(errors: int, total: int) -> dict:
    low, high = wilson(errors, total)
    return {"errors": errors, "attempts": total, "rate": None if total == 0 else errors / total,
            "ci95": [low, high]}


def load(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for number, row in enumerate(rows, start=2):
        kind = (row.get("presentation") or "").strip().lower()
        if kind not in ("genuine", "impostor", "attack"):
            raise ValueError(f"line {number}: presentation must be genuine, impostor or attack")
        if kind == "attack" and not (row.get("species") or "").strip():
            raise ValueError(f"line {number}: attack rows need a species")
        if not (row.get("state") or "").strip():
            raise ValueError(f"line {number}: missing state")
        row["presentation"] = kind
    return rows


def _accepted(row: dict) -> bool:
    return row["state"].strip().upper() == "VERIFIED"


def _attack_suspected(row: dict) -> bool:
    return row["state"].strip().upper() == "REJECTED" and row.get("reason", "").startswith(ATTACK_REASONS)


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def evaluate(rows: list[dict]) -> dict:
    genuine = [r for r in rows if r["presentation"] == "genuine"]
    impostor = [r for r in rows if r["presentation"] == "impostor"]
    attacks = [r for r in rows if r["presentation"] == "attack"]

    species = defaultdict(list)
    for row in attacks:
        species[row["species"].strip().lower()].append(row)
    apcer = {name: rate(sum(_accepted(r) for r in group), len(group)) for name, group in sorted(species.items())}
    worst = max(apcer.items(), key=lambda item: (item[1]["rate"] or 0.0, item[1]["ci95"][1]), default=None)

    bpcer = rate(sum(_attack_suspected(r) for r in genuine), len(genuine))
    genuine_reject = rate(sum(not _accepted(r) for r in genuine), len(genuine))
    fmr = rate(sum(_accepted(r) for r in impostor), len(impostor))

    latencies = []
    for row in genuine:
        if _accepted(row):
            try:
                latencies.append(float(row.get("latency_ms") or ""))
            except ValueError:
                pass

    per_subject = defaultdict(lambda: {"genuine": [0, 0], "attack": [0, 0], "impostor": [0, 0]})
    for row in rows:
        counts = per_subject[row.get("subject", "").strip() or "unknown"][row["presentation"]]
        counts[1] += 1
        if row["presentation"] == "genuine":
            counts[0] += not _accepted(row)
        else:
            counts[0] += _accepted(row)

    acer = None
    if worst is not None and worst[1]["rate"] is not None and bpcer["rate"] is not None:
        acer = (worst[1]["rate"] + bpcer["rate"]) / 2

    return {
        "attempts": len(rows),
        "subjects": len(per_subject),
        "apcer_by_species": apcer,
        "apcer_worst": None if worst is None else {"species": worst[0], **worst[1]},
        "bpcer": bpcer,
        "genuine_reject_rate": genuine_reject,
        "fmr": fmr,
        "acer": acer,
        "genuine_latency_ms": {"n": len(latencies), "median": _percentile(latencies, 0.5),
                               "p95": _percentile(latencies, 0.95)},
        "per_subject": {name: {kind: {"errors": c[0], "attempts": c[1]} for kind, c in kinds.items() if c[1]}
                        for name, kinds in sorted(per_subject.items())},
        "notes": [
            "Accept means the final state was VERIFIED; every other outcome is a reject.",
            "Rates are system level (identity and HazePAD together).",
            "Intervals are 95% Wilson score intervals and assume independent attempts.",
        ],
    }


def _fmt(entry: dict) -> str:
    if entry["attempts"] == 0:
        return "no attempts"
    low, high = entry["ci95"]
    return f"{entry['errors']}/{entry['attempts']} = {100 * entry['rate']:.1f}%  (95% CI {100 * low:.1f}-{100 * high:.1f}%)"


def report(result: dict) -> str:
    lines = [f"{result['attempts']} attempts from {result['subjects']} subjects", ""]
    lines.append("Attack presentations accepted (APCER, per species):")
    if not result["apcer_by_species"]:
        lines.append("  none recorded")
    for name, entry in result["apcer_by_species"].items():
        lines.append(f"  {name:<18} {_fmt(entry)}")
    if result["apcer_worst"]:
        lines.append(f"  worst species: {result['apcer_worst']['species']}")
    lines += ["", f"Genuine attempts flagged as attacks (BPCER): {_fmt(result['bpcer'])}",
              f"Genuine attempts not verified (any reason): {_fmt(result['genuine_reject_rate'])}",
              f"Zero-effort impostors accepted (FMR):       {_fmt(result['fmr'])}"]
    if result["acer"] is not None:
        lines.append(f"ACER (for comparison only):                 {100 * result['acer']:.1f}%")
    latency = result["genuine_latency_ms"]
    if latency["n"]:
        lines.append(f"Genuine verified latency: median {latency['median']:.0f} ms, P95 {latency['p95']:.0f} ms (n={latency['n']})")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("trials", help="CSV written by tools/pad_trial.py")
    parser.add_argument("--json", help="also write the full result as JSON to this path")
    args = parser.parse_args(argv)
    try:
        result = evaluate(load(args.trials))
    except (OSError, ValueError) as exc:
        print(f"Cannot evaluate: {exc}", file=sys.stderr)
        return 2
    print(report(result))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
