# HazePAD

HazePAD (Haze Presentation Attack Detection) decides whether the face in front of the camera is a live person and not a photo, a screen, a recording, a mask or an injected video. It runs fully offline on an ordinary RGB webcam. It does not identify anyone: identity is a separate check (SFace), and both must agree before an attempt can be verified.

**No RGB-only system can promise to stop every attack.** HazePAD is built to reject attempts when evidence is missing or unclear, and its real error rates must be measured on your own camera with the protocol in [BENCHMARKS.md](BENCHMARKS.md). Keep your Windows PIN or password; face unlock only ever types it for you.

## The rule that matters most

Every layer can return "not enough evidence". The decision engine treats that as "no", never as "probably fine". A missing model, a failed inference, missing landmarks, a stale frame, a camera that cannot be checked or a timeout all end without VERIFIED.

An attempt is VERIFIED only when **all** of these hold, on one continuous face track:

1. at least 5 fresh frames spanning at least 450 ms, with no repeated, stale or out-of-order frames;
2. identity: at least 3 frames match the enrolled templates and the recent median is above the session threshold, with no two recent frames clearly belonging to someone else;
3. passive AI: at least 3 frames on both anti-spoofing models, no spoof frames, at most one in five frames uncertain or missing, and a high median of the weaker model;
4. screen cues: no frame above the "uncertain" level, or else a challenge was passed;
5. temporal: a natural cue (blink, expression change or non-rigid motion) and no planar or handheld-display doubt, **or** a randomised challenge passed with measured parallax.

## Layers

### 1. Quality (`engine/quality_assessment.py`)

Face size, brightness, overexposure, sharpness, detector confidence, head pose and a second face. A poor frame is a hint to the user ("Move a little closer", "Insufficient lighting") and does not count as evidence. Expensive layers run only on frames that pass.

### 2. Passive AI (`engine/antispoof/passive_pad.py`)

Two pretrained MiniFASNet models from Silent-Face-Anti-Spoofing (Apache-2.0): MiniFASNetV2 on a 2.7x face crop and MiniFASNetV1-SE on a 4.0x crop, so one sees the face and the other sees more context (bezels, hands, paper edges). They were converted to ONNX by `training/export_onnx.py`, which compares the ONNX output with PyTorch on 67 inputs (3 real face crops and 64 random tensors) through both ONNX Runtime and OpenCV DNN: the largest logit difference was 3.8e-6 and the predicted class agreed on all 67 (`models/minifasnet_conversion_report.json`). Preprocessing follows the reference code exactly.

Aggregation is deliberately not an average:

- per frame, a frame is **live** only if both models' real-face probability passes the frame threshold; **spoof** if both are low; otherwise **uncertain**, and a large disagreement between the models is always uncertain;
- per session, two spoof frames end the attempt as REJECTED; LIVE needs at least 3 frames, no spoof frames, at most one in five frames uncertain or missing, and a high median of the per-frame minimum of the two models.

These models were trained on public datasets that do not match every webcam, skin tone, lighting condition or attack instrument. They are one layer, not the decision.

### 3. Classical screen and print cues (`engine/antispoof/screen_analysis.py`)

What was useful in the 1.x checks, turned into graded scores: raster texture and chrominance on the cheeks, FFT high-frequency energy, Moiré peaks, specular glare, a colour-ratio cue, LBP texture entropy and phone bezel edges. They are combined with a noisy-OR into one suspicion value.

They can make an attempt uncertain (a challenge is required) or, when very high on two frames, count as spoof evidence. **They can never approve.** Low suspicion only means "no screen cue seen", because bezels and pixel grids are often invisible to a webcam.

### 4. Temporal liveness (`engine/antispoof/temporal_pad.py`)

Works on 2D landmarks over consecutive fresh frames. It does not use MediaPipe's inferred z coordinate as depth.

- **Frame integrity**: timestamps and sequence numbers must increase, frames must be fresh, repeated identical frames fail the attempt, and long gaps reset the track.
- **Track continuity**: the box moves plausibly and consecutive identity embeddings stay consistent, so evidence never carries over from one person to another. If no usable face is seen for more than 0.6 s, the track and all evidence reset, so a face that comes back has to earn fresh evidence.
- **Natural cues**: blinks (eye aspect ratio and blendshapes, fused so one blink counts once), expression changes, and non-rigid motion, which is landmark motion that the best single homography cannot explain.
- **Planar motion**: a face that moves a lot but fits one homography almost exactly behaves like a flat surface. With the passive models unconvinced this rejects; otherwise it requires a head-turn challenge.
- **Handheld display**: Farneback optical flow around the face moving with the face suggests a phone or photo held in a hand. This requires a challenge.

A replayed video of the real user shows blinks and non-rigid motion. Temporal liveness cannot stop that alone, which is why layers 2, 3 and 5 exist.

### 5. Randomised challenge (`engine/antispoof/challenge.py`)

Asked for only when the evidence is uncertain, or when no natural cue appears within 1.5 s. The action is drawn with the operating system's CSPRNG after the attempt has started, from: turn left, turn right, look up, smile, blink twice (look down and open mouth are available too). It is bound to the attempt and the current face track, expires after 4.5 s, and passes only if the action is measured and held for 2 frames. Head movements must also show new non-rigid (parallax) motion, so tilting a photo does not count. The opposite action fails at once. At most two challenges per attempt.

**Accessibility:** `challenge.allowed` in `data\hazepad_config.json` can drop actions you cannot do. At least one must stay. If challenges are hard, use your PIN; face unlock is never required.

### 6. Active illumination (`engine/antispoof/illumination.py`), experimental, off

A research module that tints the screen and measures how facial regions respond. It is **not referenced by the decision engine** and cannot affect a sign-in. It exists only to collect consented research measurements and must be validated on independent data before any use.

### 7. Camera integrity (`engine/antispoof/camera_integrity.py`)

The DirectShow device at the configured index is identified by name and device path. Known virtual cameras (OBS, ManyCam, XSplit, Snap Camera and others) and software devices without a hardware path are refused. A device change behind the same index, or a camera that cannot be confirmed, requires a challenge. Frozen, repeated and out-of-order frames are caught by layer 4.

This does not stop an attacker who controls Windows or the camera driver, or a hardware device that replays video. Haze Unlock does not claim complete injection protection.

## Identity (`engine/identity_engine.py`)

SFace 128-d embeddings, L2-normalised. Each frame is compared with all templates in one matrix product and scored as the mean of the top 3 cosine similarities. A frame counts as a match above the frame threshold. The session needs at least 3 matching frames and a recent median above the session threshold. Two recent frames below the hard-reject level end the attempt as "different person".

Cosine similarities are not probabilities, so the app never shows them as a percentage. The default thresholds are uncalibrated starting points; `training/calibrate.py` proposes tighter values from your own recorded genuine and impostor attempts.

## Enrolment (`engine/enrollment.py`)

26 samples over seven guided steps: straight (7), left (4), right (4), up (3), down (3), smile (3), neutral (2). Pose and expression are measured, not assumed. During enrolment the same pipeline runs with passive PAD, temporal liveness and camera checks. Enrolment aborts on a replayed or frozen feed, a person change, a component failure, passive spoof evidence or repeated strong screen cues. It finishes only with passive live evidence, a natural cue and measured parallax, then curates templates (outliers and near-duplicates removed, at least 18 kept). Replacing an existing profile first needs Windows to confirm you (Windows Security prompt). The new profile replaces the old one atomically, so a cancelled or failed enrolment keeps the old profile. No photos are stored.

## Thresholds

All thresholds are in `engine/hazepad_config.py`, each with a floor and ceiling. `data\hazepad_config.json` can override them, but a value outside the safe range is ignored, so a tampered file cannot switch anti-spoofing off. The defaults are conservative engineering values, not calibrated measurements. The desktop app shows what is checked but does not expose thresholds.

## Models and licences

All models run locally and are pinned by size and SHA-256 in `models/model_manifest.json`. A mismatch stops the engine instead of loading something else.

| Model | Use | Licence | Source |
|---|---|---|---|
| YuNet 2023mar | Face detection | MIT | opencv_zoo |
| SFace 2021dec | Identity embedding | Apache-2.0 | opencv_zoo |
| MediaPipe Face Landmarker (float16 v1) | 478 landmarks and blendshapes | Apache-2.0 | Google MediaPipe |
| MiniFASNetV2 2.7_80x80 | Passive PAD | Apache-2.0 | minivision-ai/Silent-Face-Anti-Spoofing, converted by `training/export_onnx.py` |
| MiniFASNetV1-SE 4.0_80x80 | Passive PAD | Apache-2.0 | same |

No temporal CNN or MobileNetV3 PAD model is shipped. No pretrained model with clear provenance and licence was available, and an untrained or placeholder model must not be used for authentication. Training one needs a licensed dataset and consented data; `training/` has the evaluation and calibration tools that such work would need.

## What HazePAD cannot promise

- High-quality 3D masks and silicone masks may pass. RGB has no depth sensor.
- A high-resolution video replay on a good display, played by someone who can respond to challenges, may pass in some conditions.
- AI-generated or deepfake video injected through a compromised driver or a hardware HDMI-to-USB device bypasses camera integrity checks.
- Identical twins and close relatives may match.
- Error rates depend on camera, lighting and population. None are claimed until measured.
