# Benchmarks and measurement protocol

This page separates three things: what was **measured**, what is only **estimated**, and what still **has to be measured** on real hardware with real attacks. No anti-spoofing error rate is claimed for Haze Unlock 2.0 yet, because none has been measured with physical attacks.

## 1. Measured: processing speed (cloud CPU, not a laptop)

`python tools/benchmark.py --frames 300` on the development machine.

| Machine | |
|---|---|
| CPU | Intel Xeon @ 2.30 GHz, 4 vCPUs (cloud VM) |
| OS | Linux (glibc 2.39), Python 3.12.3 |
| Libraries | OpenCV 5.1.0, ONNX Runtime 1.32.0 (passive models), MediaPipe 1.3.0 |
| Input | 640 px wide frames made from the three bundled reference images with small random rotations and shifts |

| Stage (per frame) | Median | P95 |
|---|---|---|
| Face detection (YuNet) | 10.5 ms | 12.2 ms |
| Landmarks (MediaPipe Face Landmarker) | 11.3 ms | 12.2 ms |
| Identity embedding (SFace) | 6.5 ms | 7.3 ms |
| Passive PAD (both MiniFASNet models) | 8.0 ms | 8.6 ms |
| Screen and print cues | 6.5 ms | 9.1 ms |
| **Whole frame** | **44.4 ms** | **49.0 ms** |

| Other | Result |
|---|---|
| Model load and checksum verification | 241 ms |
| Warm-up inference | 128 ms |
| Identity match against 40 templates | 0.01 ms |
| Dense mesh drawing (display only, no longer on the sign-in path) | 1.6 ms |
| Usable frames | 300 of 300 |

What this does **not** include: camera start-up, auto-exposure settling, Windows lock-screen timing, or a person actually moving. Laptop CPUs may be faster or slower than this VM.

## 2. Estimated: earliest possible decision

The decision engine needs at least 5 fresh frames spanning at least 450 ms. With the 44 ms frame cost above, the earliest moment a VERIFIED decision can be reached after the first usable frame is about **494 ms** at either 15 or 30 frames per second. This is a lower bound from arithmetic, not a measurement of a real unlock. In practice the attempt also waits for a natural cue such as a blink (up to 1.5 s before a challenge is asked for), and a challenge adds 2 to 5 s.

How this compares with the spec's targets:

| Target in the spec | Status |
|---|---|
| Warm verification 300 to 700 ms | Not measured end to end. The evidence window alone sets a floor of about 0.5 s. |
| Lock-screen unlock 0.8 to 1.5 s | Not measured. Needs a Windows test machine with a real camera. |
| Cold start 1 to 2.5 s | Models load in about 0.4 s on the VM. Camera start-up not measured. |
| Challenge 2 to 5 s | By design: a challenge is valid for 4.5 s. Not measured with users. |

No security check was weakened to reach a latency target.

## 3. Measured: model conversion

`training/export_onnx.py` compared PyTorch with ONNX Runtime and OpenCV DNN on 67 inputs per model (3 real face crops, 64 random tensors). Largest logit difference: 3.8e-6 (MiniFASNetV2) and 3.7e-6 (MiniFASNetV1-SE). Predicted class agreed on 67 of 67 for both. Full numbers: `models/minifasnet_conversion_report.json`.

## 4. Measured: automated tests

174 Python tests pass (one Windows-only test skipped on Linux), and the native C++ protocol tests pass under MinGW. These include the real models on the bundled reference images: the two attack images are rejected by the passive layer within 2 to 3 frames, and a moving flat photo of the enrolled face is never verified (it is sent to a challenge, which a photo cannot pass).

**These tests prove the logic does what it says. They are not evidence of spoof resistance.** Three sample images cannot represent real cameras, lighting, people or attack instruments.

## 5. To be measured: physical presentation attack testing

Use a spare Windows machine or a disposable VM with USB camera pass-through. Do not register the provider on your main installation until this has been done.

### Equipment and conditions

Record for every session: camera model and resolution, room lighting (daylight, office, dim), display used for attacks (model, OLED or LCD, brightness), printer and paper, distance.

### Presentation types

| Type | Suggested attempts per condition |
|---|---|
| Genuine: the enrolled user, normal use | 50 |
| Impostor: another consenting person, zero effort | 30 per person, several people |
| Print: matte and glossy, flat and curved | 30 each |
| Cut-out print with eye holes | 30 |
| Phone photo, phone video replay (OLED and LCD if possible) | 30 each |
| Tablet and monitor replay | 30 each |
| Video with a person responding to challenges | 30 |
| Virtual camera (OBS) feeding a video | 10 |
| Mask (if available) | 30 |

Ask every participant for explicit consent before recording. The recorder stores outcomes and session medians only, never images. Use labels such as `p02`, not names.

### Recording and evaluating

```powershell
python tools\pad_trial.py --subject owner --presentation genuine --trials 50
python tools\pad_trial.py --subject owner --presentation attack --species phone_replay --trials 30
python tools\pad_trial.py --subject p02 --presentation impostor --trials 30
python training\evaluate.py trials.csv --json results.json
```

`evaluate.py` reports, at system level (identity and HazePAD together):

- **APCER per attack species** (share of attacks accepted) and the worst species;
- **BPCER** (share of genuine attempts flagged as an attack);
- **genuine reject rate** for any reason, which is what the user feels;
- **FMR** (zero-effort impostors accepted);
- ACER, for comparison with papers only;
- genuine latency median and P95;
- a 95% Wilson confidence interval for every rate, and a per-subject breakdown.

With zero accepted attacks in 30 tries, the 95% upper bound is still about 11%. To show an APCER below 1% you need roughly 300 to 400 attempts of that species with no accepts. Attempts by one person are correlated, so more people beat more attempts.

### Calibration

```powershell
python training\calibrate.py trials.csv           # shows a proposal
python training\calibrate.py trials.csv --write   # writes data\hazepad_config.json
```

It proposes tighter identity and passive thresholds that separate your recorded genuine attempts from impostors and attacks, never lower than the defaults and never past each setting's ceiling. Re-run the trials afterwards and report the new numbers, not the old ones.

### Reporting results

Report the setup, the counts, every rate with its interval, and the attacks that got through. Do not round "0 of 30" to "0%". Do not report targets as results.
