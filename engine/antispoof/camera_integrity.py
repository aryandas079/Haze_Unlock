"""Layer 7: reasonable camera-integrity checks for ordinary RGB webcams.

* The DirectShow device at the configured index is identified by friendly name and device
  path, in the same enumeration order OpenCV uses. Known virtual cameras and software
  filters without a hardware device path are refused.
* A change of the physical device behind the configured index is reported, so the session
  needs a challenge and the event is logged.
* Repeated, stale and out-of-order frames are caught by the temporal layer.

None of this can stop an attacker who controls the operating system or a malicious camera
driver; see docs/THREAT_MODEL.md.
"""
from __future__ import annotations

import ctypes
import logging
import re
import sys
import threading
from dataclasses import dataclass

log = logging.getLogger("hazepad.camera")

VIRTUAL_NAME_PATTERNS = (
    "virtual", "obs-camera", "obs camera", "manycam", "xsplit", "snap camera", "e2esoft", "vcam",
    "splitcam", "droidcam", "iriun", "ivcam", "epoccam", "nvidia broadcast", "youcam",
    "chromacam", "mmhmm", "logi capture", "fake", "webcamoid", "akvcam", "unity video capture",
    "newtek ndi", "ndi webcam", "vmix", "streamlabs", "camtwist", "sparkocam", "altercam", "avatarify",
    "deepfacelive", "camerahub", "screen capture", "desktop capture", "dshow-capture",
)
# Short product names matched as whole words only.
VIRTUAL_NAME_WORDS = ("camo", "ndi", "obs")
HARDWARE_PATH_PREFIXES = ("\\\\?\\usb#", "\\\\?\\pci#", "\\\\?\\hid#", "\\\\?\\acpi#", "\\\\?\\root#image",
                          "\\\\?\\usbvideo#", "\\\\?\\vusb#")


@dataclass(frozen=True)
class CameraDevice:
    index: int
    name: str
    path: str


@dataclass(frozen=True)
class CameraTrust:
    status: str        # "trusted", "virtual", "unverified"
    name: str = ""
    reason: str = ""
    path_hint: str = ""  # vendor/product part of the path only, for diagnostics


def classify(device: CameraDevice | None) -> CameraTrust:
    if device is None:
        return CameraTrust("unverified", reason="device_not_found")
    name = device.name.lower()
    words = set(re.findall(r"[a-z0-9]+", name))
    if any(pattern in name for pattern in VIRTUAL_NAME_PATTERNS) or words & set(VIRTUAL_NAME_WORDS):
        return CameraTrust("virtual", device.name, "known_virtual_camera")
    path = device.path.lower()
    if not path:
        return CameraTrust("virtual", device.name, "software_filter_without_device")
    hint = path.split("#")[1] if path.count("#") >= 2 else ""
    if path.startswith(HARDWARE_PATH_PREFIXES):
        return CameraTrust("trusted", device.name, "hardware_device", hint)
    # Frame-server and sensor-group devices (\\?\swd#...) are used by some built-in
    # cameras and also by Media Foundation virtual cameras; ask for a challenge.
    return CameraTrust("unverified", device.name, "software_device_path", hint)


# --- DirectShow enumeration through raw COM vtables (no extra dependency) -------------

class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text: str) -> "_GUID":
        import uuid
        value = uuid.UUID(text)
        data4 = (ctypes.c_ubyte * 8).from_buffer_copy(value.bytes[8:])
        return cls(value.time_low, value.time_mid, value.time_hi_version, data4)


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("value", ctypes.c_void_p), ("extra", ctypes.c_void_p)]


CLSID_SystemDeviceEnum = "62BE5D10-60EB-11d0-BD3B-00A0C911CE86"
IID_ICreateDevEnum = "29840822-5B84-11D0-BD3B-00A0C911CE86"
CLSID_VideoInputDeviceCategory = "860BB310-5D01-11d0-BD3B-00A0C911CE86"
IID_IPropertyBag = "55272A00-42CB-11CE-8135-00AA004BB851"
VT_BSTR = 8


def _method(pointer, index, restype, *argtypes):
    vtable = ctypes.cast(ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])


def _release(pointer):
    if pointer:
        _method(pointer, 2, ctypes.c_ulong)(pointer)


def _read_property(bag, name: str) -> str:
    oleaut32 = ctypes.windll.oleaut32
    variant = _VARIANT()
    hr = _method(bag, 3, ctypes.c_long, ctypes.c_wchar_p, ctypes.POINTER(_VARIANT), ctypes.c_void_p)(
        bag, name, ctypes.byref(variant), None)
    try:
        if hr == 0 and variant.vt == VT_BSTR and variant.value:
            return ctypes.wstring_at(variant.value)
        return ""
    finally:
        oleaut32.VariantClear(ctypes.byref(variant))


def enumerate_directshow() -> list[CameraDevice] | None:
    """Video input devices in DirectShow order, or None when enumeration is unavailable."""
    if sys.platform != "win32":
        return None
    ole32 = ctypes.windll.ole32
    initialized = ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
    devices: list[CameraDevice] = []
    dev_enum = ctypes.c_void_p()
    enum_moniker = ctypes.c_void_p()
    try:
        clsid, iid = _GUID.parse(CLSID_SystemDeviceEnum), _GUID.parse(IID_ICreateDevEnum)
        if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(dev_enum)) != 0:
            return None
        category = _GUID.parse(CLSID_VideoInputDeviceCategory)
        hr = _method(dev_enum, 3, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p),
                     ctypes.c_uint32)(dev_enum, ctypes.byref(category), ctypes.byref(enum_moniker), 0)
        if hr != 0 or not enum_moniker:  # S_FALSE (1): no devices
            return devices if hr == 1 else None
        bag_iid = _GUID.parse(IID_IPropertyBag)
        index = 0
        while True:
            moniker = ctypes.c_void_p()
            fetched = ctypes.c_ulong()
            if _method(enum_moniker, 3, ctypes.c_long, ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p),
                       ctypes.POINTER(ctypes.c_ulong))(enum_moniker, 1, ctypes.byref(moniker),
                                                       ctypes.byref(fetched)) != 0 or not moniker:
                break
            bag = ctypes.c_void_p()
            try:
                if _method(moniker, 9, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_GUID),
                           ctypes.POINTER(ctypes.c_void_p))(moniker, None, None, ctypes.byref(bag_iid),
                                                            ctypes.byref(bag)) == 0 and bag:
                    devices.append(CameraDevice(index, _read_property(bag, "FriendlyName"),
                                                _read_property(bag, "DevicePath")))
                else:
                    devices.append(CameraDevice(index, "", ""))
            finally:
                _release(bag)
                _release(moniker)
            index += 1
        return devices
    except (OSError, ValueError, AttributeError) as exc:
        log.warning("DirectShow enumeration failed: %s", exc)
        return None
    finally:
        _release(enum_moniker)
        _release(dev_enum)
        if initialized in (0, 1):
            ole32.CoUninitialize()


class CameraIntegrityMonitor:
    """Caches the device identity per index and reports source changes between sessions."""

    def __init__(self, enumerate_fn=enumerate_directshow):
        self._enumerate = enumerate_fn
        self._lock = threading.Lock()
        self._known_paths: dict[int, str] = {}
        self.last: CameraTrust | None = None

    def check(self, index: int) -> CameraTrust:
        with self._lock:
            devices = self._enumerate()
            if devices is None:
                self.last = CameraTrust("unverified", reason="enumeration_unavailable")
                return self.last
            device = next((d for d in devices if d.index == index), None)
            trust = classify(device)
            if device is not None and trust.status == "trusted":
                previous = self._known_paths.get(index)
                self._known_paths[index] = device.path
                if previous is not None and previous != device.path:
                    trust = CameraTrust("unverified", device.name, "camera_source_changed", trust.path_hint)
            self.last = trust
            return trust
