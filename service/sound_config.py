import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
import time
import wave
import winsound

CONFIG_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "presence_config.json",
)

MEDIA_DIR = r"C:\Windows\Media"
# Must match SoundNames in Desktop\SoundPickers.cs. Only files that exist on this PC are offered.
# (file name in C:\Windows\Media, label shown in the app). Labels are plain descriptions, not the file names.
SOUND_NAMES = [
    ("Windows Unlock", "Open Door"), ("Windows Logon", "Welcome"),
    ("Windows Notify System Generic", "Soft Tap"), ("Windows Notify Calendar", "Bell"),
    ("Windows Notify Messaging", "Bubble"), ("Windows Background", "Pulse"),
    ("Windows Proximity Notification", "Glow"), ("Windows Message Nudge", "Nudge"),
    ("Chimes", "Wind Chimes"), ("Chord", "Harmony"), ("Ding", "Ping"), ("Tada", "Fanfare"),
    ("Speech On", "Rise"), ("Alarm01", "Sunrise"), ("Ring01", "Echo"),
]


def available_sounds():
    presets = [("Haze Chime", "default")]
    for file_name, label in SOUND_NAMES:
        path = os.path.join(MEDIA_DIR, file_name + ".wav")
        if os.path.exists(path):
            presets.append((label, path))
    presets.append(("Silent", "none"))
    return presets


SOUND_PRESETS = available_sounds()


def load_sound():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            return json.load(handle).get("sound", "default")
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return "default"


def load_failure_sound():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            return json.load(handle).get("failure_sound", "none")
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return "none"


def save_sound(sound_choice):
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    data = {}
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
                data = json.load(handle)
    except Exception:
        data = {}

    data["sound"] = sound_choice
    with open(CONFIG_FILE, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


class _WAVEOUTCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("vDriverVersion", wintypes.UINT),
        ("szPname", wintypes.WCHAR * 32),
        ("dwFormats", wintypes.DWORD),
        ("wChannels", wintypes.WORD),
        ("wReserved1", wintypes.WORD),
        ("dwSupport", wintypes.DWORD),
    ]


class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_char_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


_EXCLUDE_AUDIO_TOKENS = ("headphone", "headset", "ear", "buds", "bluetooth", "airpods", "hands-free", "hdmi", "display", "virtual")


def find_system_speaker_device():
    """Return the winmm waveOut device ID for the built-in device speakers (never headphones/Bluetooth)."""
    try:
        winmm = ctypes.windll.winmm
        num_devs = winmm.waveOutGetNumDevs()
        if num_devs == 0:
            return 0xFFFFFFFF  # WAVE_MAPPER
        names = []
        for idx in range(num_devs):
            caps = _WAVEOUTCAPSW()
            if winmm.waveOutGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                names.append((idx, caps.szPname.lower()))
        # Pass 1: Explicit internal "speaker" without headphone/bluetooth/usb tokens
        for idx, name in names:
            if "speaker" in name and not any(tok in name for tok in _EXCLUDE_AUDIO_TOKENS):
                return idx
        # Pass 2: Any device containing "speaker"
        for idx, name in names:
            if "speaker" in name:
                return idx
        # Pass 3: Any non-headphone / non-bluetooth device
        for idx, name in names:
            if not any(tok in name for tok in _EXCLUDE_AUDIO_TOKENS):
                return idx
    except Exception:
        pass
    return 0


def _play_wav_on_speakers_sync(wav_path):
    try:
        with wave.open(wav_path, "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            framerate = wf.getframerate()
            pcm_data = wf.readframes(wf.getnframes())
        if not pcm_data:
            return
        winmm = ctypes.windll.winmm
        wfx = _WAVEFORMATEX(
            wFormatTag=1,  # WAVE_FORMAT_PCM
            nChannels=channels,
            nSamplesPerSec=framerate,
            nAvgBytesPerSec=framerate * channels * sample_width,
            nBlockAlign=channels * sample_width,
            wBitsPerSample=sample_width * 8,
            cbSize=0,
        )
        dev_id = find_system_speaker_device()
        h_wave = ctypes.c_void_p()
        mr = winmm.waveOutOpen(ctypes.byref(h_wave), dev_id, ctypes.byref(wfx), 0, 0, 0)
        if mr != 0:
            mr = winmm.waveOutOpen(ctypes.byref(h_wave), 0xFFFFFFFF, ctypes.byref(wfx), 0, 0, 0)
        if mr != 0 or not h_wave:
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return
        buf = ctypes.create_string_buffer(pcm_data)
        hdr = _WAVEHDR(lpData=ctypes.cast(buf, ctypes.c_char_p), dwBufferLength=len(pcm_data))
        winmm.waveOutPrepareHeader(h_wave, ctypes.byref(hdr), ctypes.sizeof(hdr))
        winmm.waveOutWrite(h_wave, ctypes.byref(hdr), ctypes.sizeof(hdr))
        deadline = time.monotonic() + 4.0
        while not (hdr.dwFlags & 0x00000001) and time.monotonic() < deadline:  # WHDR_DONE
            time.sleep(0.02)
        winmm.waveOutUnprepareHeader(h_wave, ctypes.byref(hdr), ctypes.sizeof(hdr))
        winmm.waveOutClose(h_wave)
    except Exception:
        try:
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception:
            pass


def resolve_sound_path(sound_val):
    if not sound_val or sound_val == "none":
        return None
    if sound_val == "default":
        asset = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets",
            "hello_verified.wav",
        )
        if os.path.exists(asset):
            return asset
        fallback = r"C:\Windows\Media\Windows Notify.wav"
        return fallback if os.path.exists(fallback) else None
    return sound_val if os.path.exists(sound_val) else None


def play_on_speakers(sound_val):
    """Play sound asynchronously routed directly to the device's built-in speakers."""
    path = resolve_sound_path(sound_val)
    if not path:
        return
    threading.Thread(target=_play_wav_on_speakers_sync, args=(path,), name="haze-speaker-audio", daemon=True).start()


def play_preview(sound_val):
    play_on_speakers(sound_val)


def prompt_sound():
    print("\nSelect unlock feedback sound:")
    for index, (name, _) in enumerate(SOUND_PRESETS, 1):
        print(f"  {index}. {name}")
    print("  P<number> to preview sound (e.g. P1, P2)")
    print("  Custom path (e.g. C:\\path\\to\\custom.wav)")

    while True:
        choice = input(f"\nSelect sound [1-{len(SOUND_PRESETS)}] (default: 1): ").strip()
        if not choice:
            return "default"

        if choice.upper().startswith("P") and choice[1:].isdigit():
            idx = int(choice[1:])
            if 1 <= idx <= len(SOUND_PRESETS):
                val = SOUND_PRESETS[idx - 1][1]
                print(f"Previewing: {SOUND_PRESETS[idx - 1][0]}")
                play_preview(val)
                continue
            else:
                print("Invalid preview number.")
                continue

        if choice.isdigit() and 1 <= int(choice) <= len(SOUND_PRESETS):
            val = SOUND_PRESETS[int(choice) - 1][1]
            play_preview(val)
            return val

        if os.path.isfile(choice) and choice.lower().endswith(".wav"):
            play_preview(choice)
            return choice

        print(f"Invalid choice. Enter 1-{len(SOUND_PRESETS)} or a valid .wav file path.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--set", type=str, help="Set sound directly ('default', 'none', or path)")
    args = parser.parse_args()

    if args.set:
        save_sound(args.set)
        print(f"Unlock sound updated to: {args.set}")
    elif args.interactive or len(sys.argv) == 1:
        chosen = prompt_sound()
        save_sound(chosen)
        for name, val in SOUND_PRESETS:
            if val == chosen:
                print(f"\n[SUCCESS] Unlock sound set to: {name}")
                break
        else:
            print(f"\n[SUCCESS] Unlock sound set to custom: {chosen}")
