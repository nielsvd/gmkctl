#!/usr/bin/env python3
"""gmkctl - Lightweight CLI for Zuoya GMK keyboards (GMK87, GMK104, etc.) on macOS and Linux.

Uses only the Python standard library for clock sync, lighting, presets, slot switching,
status, reset, and serving the local WebHID UI:
  - macOS: built-in IOKit.framework via ctypes (or optional Homebrew libhidapi)
  - Linux: /dev/hidraw* directly via sysfs and os/select (or optional libhidapi)

Pillow (PIL) is imported only when using the CLI `upload` command.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import ctypes.util
import datetime
import errno
import http.server
import io
import json
import os
import select
import socketserver
import sys
import threading
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

VERSION = "0.1.0"

DEFAULT_VENDOR_ID = 0x320F
DEFAULT_PRODUCT_ID = 0x5055
DEFAULT_INTERFACE = 3
VENDOR_USAGE_PAGE = 0xFF1C
VENDOR_USAGE_PAGE_MARKER = b"\x06\x1c\xff"

REPORT_ID = 0x04
REPORT_SIZE = 64
MAX_PAYLOAD_LEN = 56
CONFIG_SIZE = 48
DISPLAY_WIDTH = 240
DISPLAY_HEIGHT = 135
FRAME_RAW_BYTES = DISPLAY_WIDTH * DISPLAY_HEIGHT * 2  # 64,800
FRAME_PADDED_BYTES = (FRAME_RAW_BYTES + 0x7FFF) & ~0x7FFF  # 65,536
DEFAULT_MAX_FRAMES = 36
PROTOCOL_MAX_FRAMES = 90
MIN_FRAME_DELAY_MS = 60
MAX_FRAME_DELAY_MS = 65535
DEFAULT_FRAME_DELAY_MS = 100

FACTORY_DEFAULT_CONFIG = bytes.fromhex(
    "000809020001ffffff0000000000000000000000ff000000000000ff000902ff00000155431502141025002c01000400"
)

UNDERGLOW_EFFECTS: list[str] = [
    "off",
    "horizontal-dimming-wave",
    "horizontal-pulse-wave",
    "waterfall",
    "full-cycling-colors",
    "breathing",
    "full-one-color",
    "glow-pressed-key",
    "glow-spreading",
    "glow-row",
    "random-pattern",
    "rainbow-cycle",
    "rainbow-waterfall",
    "wave-from-center",
    "circling-jk",
    "raining",
    "wave-left-right",
    "slow-saturation-cycle",
    "slow-rainbow-from-center",
]

LED_MODES: list[str] = [
    "blinking-one-color",
    "pulse-rainbow",
    "blinking-one-color-alt",
    "fixed-color",
    "fixed-color-alt",
]

LED_COLORS: list[str] = [
    "red",
    "orange",
    "yellow",
    "green",
    "teal",
    "blue",
    "purple",
    "white",
    "off",
]

DISPLAY_SLOTS: dict[str, int] = {
    "0": 0,
    "clock": 0,
    "time": 0,
    "1": 1,
    "slot0": 1,
    "2": 2,
    "slot1": 2,
}

BUILTIN_PRESETS: dict[str, dict[str, Any]] = {
    "gaming": {
        "description": "Red breathing underglow with red indicator LED",
        "config": {
            "underglow": {
                "effect": 5, "brightness": 9, "speed": 1,
                "orientation": 1, "rainbow": 0,
                "hue": {"red": 255, "green": 0, "blue": 0},
            },
            "led": {"mode": 3, "saturation": 9, "rainbow": 0, "color": 0},
            "winlock": 0,
            "show_image": 0,
        },
    },
    "relaxed": {
        "description": "Low-brightness cyan breathing underglow",
        "config": {
            "underglow": {
                "effect": 5, "brightness": 3, "speed": 7,
                "orientation": 1, "rainbow": 0,
                "hue": {"red": 0, "green": 255, "blue": 255},
            },
            "led": {"mode": 3, "saturation": 3, "rainbow": 0, "color": 4},
            "winlock": 0,
            "show_image": 0,
        },
    },
    "party": {
        "description": "Fast rainbow waterfall underglow with pulse rainbow LED",
        "config": {
            "underglow": {
                "effect": 12, "brightness": 9, "speed": 0,
                "orientation": 1, "rainbow": 1,
                "hue": {"red": 255, "green": 255, "blue": 255},
            },
            "led": {"mode": 1, "saturation": 9, "rainbow": 1, "color": 0},
            "winlock": 0,
            "show_image": 0,
        },
    },
    "minimal": {
        "description": "All lighting off",
        "config": {
            "underglow": {
                "effect": 0, "brightness": 0, "speed": 5,
                "orientation": 1, "rainbow": 0,
                "hue": {"red": 0, "green": 0, "blue": 0},
            },
            "led": {"mode": 3, "saturation": 0, "rainbow": 0, "color": 8},
            "winlock": 0,
            "show_image": 0,
        },
    },
    "productivity": {
        "description": "Static medium-brightness white backlight",
        "config": {
            "underglow": {
                "effect": 6, "brightness": 4, "speed": 5,
                "orientation": 1, "rainbow": 0,
                "hue": {"red": 255, "green": 255, "blue": 255},
            },
            "led": {"mode": 3, "saturation": 5, "rainbow": 0, "color": 7},
            "winlock": 0,
            "show_image": 0,
        },
    },
    "purple-wave": {
        "description": "Purple left-right wave",
        "config": {
            "underglow": {
                "effect": 16, "brightness": 6, "speed": 4,
                "orientation": 1, "rainbow": 0,
                "hue": {"red": 128, "green": 0, "blue": 255},
            },
            "led": {"mode": 3, "saturation": 6, "rainbow": 0, "color": 6},
            "winlock": 0,
            "show_image": 0,
        },
    },
    "matrix": {
        "description": "Green rain effect",
        "config": {
            "underglow": {
                "effect": 15, "brightness": 7, "speed": 2,
                "orientation": 1, "rainbow": 0,
                "hue": {"red": 0, "green": 255, "blue": 0},
            },
            "led": {"mode": 3, "saturation": 7, "rainbow": 0, "color": 3},
            "winlock": 0,
            "show_image": 0,
        },
    },
    "sunset": {
        "description": "Warm orange breathing underglow",
        "config": {
            "underglow": {
                "effect": 5, "brightness": 6, "speed": 6,
                "orientation": 1, "rainbow": 0,
                "hue": {"red": 255, "green": 128, "blue": 0},
            },
            "led": {"mode": 3, "saturation": 6, "rainbow": 0, "color": 1},
            "winlock": 0,
            "show_image": 0,
        },
    },
}


class GMKError(Exception):
    """Base error for keyboard communication or configuration failures."""


class DeviceNotFoundError(GMKError):
    """Raised when no matching keyboard is connected."""


@dataclass
class DeviceInfo:
    path: str
    vendor_id: int
    product_id: int
    interface: int | None
    usage_page: int | None
    product: str
    manufacturer: str
    backend: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "vendor_id": f"0x{self.vendor_id:04x}",
            "product_id": f"0x{self.product_id:04x}",
            "interface": self.interface,
            "usage_page": f"0x{self.usage_page:04x}" if self.usage_page is not None else None,
            "product": self.product,
            "manufacturer": self.manufacturer,
            "backend": self.backend,
        }


# ---------------------------------------------------------------------------
# Backend 1: Linux /dev/hidraw* (stdlib only)
# ---------------------------------------------------------------------------


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _parse_uevent(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in _read_text(path).splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def discover_hidraw_devices(
    vendor_id: int = DEFAULT_VENDOR_ID,
    product_id: int = DEFAULT_PRODUCT_ID,
    sysfs_root: Path = Path("/sys/class/hidraw"),
) -> list[DeviceInfo]:
    if not sysfs_root.exists():
        return []

    found: list[DeviceInfo] = []
    for entry in sorted(sysfs_root.iterdir(), key=lambda p: p.name):
        dev_link = entry / "device"
        uevent = _parse_uevent(dev_link / "uevent")
        parts = uevent.get("HID_ID", "").split(":")
        if len(parts) != 3:
            continue
        try:
            vid = int(parts[1], 16)
            pid = int(parts[2], 16)
        except ValueError:
            continue
        if vid != vendor_id or pid != product_id:
            continue

        interface: int | None = None
        manufacturer = ""
        product = ""
        try:
            resolved = dev_link.resolve()
            for parent in (resolved, *resolved.parents):
                if interface is None and (parent / "bInterfaceNumber").exists():
                    raw_if = _read_text(parent / "bInterfaceNumber")
                    if raw_if:
                        try:
                            interface = int(raw_if, 16)
                        except ValueError:
                            pass
                if not manufacturer and (parent / "manufacturer").exists():
                    manufacturer = _read_text(parent / "manufacturer")
                if not product and (parent / "product").exists():
                    product = _read_text(parent / "product")
                if interface is not None and manufacturer and product:
                    break
        except OSError:
            pass

        usage_page: int | None = None
        try:
            rdesc = (dev_link / "report_descriptor").read_bytes()
            if VENDOR_USAGE_PAGE_MARKER in rdesc:
                usage_page = VENDOR_USAGE_PAGE
        except OSError:
            pass

        name = product or uevent.get("HID_NAME") or "GMK Keyboard"
        found.append(
            DeviceInfo(
                path=f"/dev/{entry.name}",
                vendor_id=vid,
                product_id=pid,
                interface=interface,
                usage_page=usage_page,
                product=name,
                manufacturer=manufacturer,
                backend="hidraw",
            )
        )
    return found


class HidrawTransport:
    """Direct Linux /dev/hidrawN transport using os + select."""

    def __init__(self, path: str, debug: bool = False):
        self.path = path
        self.debug = debug
        self._fd: int | None = None

    def open(self) -> None:
        if self._fd is not None:
            return
        try:
            self._fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError as exc:
            raise GMKError(
                f"Permission denied opening {self.path}. Install 50-gmk.rules to /etc/udev/rules.d/ "
                "and run: sudo udevadm control --reload-rules && sudo udevadm trigger"
            ) from exc
        except OSError as exc:
            raise GMKError(f"Failed to open {self.path}: {exc}") from exc

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def write(self, data: bytes) -> None:
        if self._fd is None:
            raise GMKError("Device is not open")
        if len(data) != REPORT_SIZE:
            raise ValueError(f"Expected {REPORT_SIZE}-byte report, got {len(data)}")
        if self.debug:
            print(f"  [TX] {data[:16].hex()}...", file=sys.stderr)
        written = os.write(self._fd, data)
        if written != len(data):
            raise GMKError(f"Short HID write: {written}/{len(data)} bytes")

    def read(self, timeout_ms: int = 150) -> bytes | None:
        if self._fd is None:
            raise GMKError("Device is not open")
        ready, _, _ = select.select([self._fd], [], [], timeout_ms / 1000.0)
        if not ready:
            return None
        try:
            data = os.read(self._fd, REPORT_SIZE)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return None
            raise GMKError(f"HID read failed: {exc}") from exc
        if not data:
            return None
        if self.debug:
            print(f"  [RX] {data[:16].hex()}...", file=sys.stderr)
        return data

    def drain(self, timeout_ms: int = 200) -> int:
        count = 0
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            if self.read(timeout_ms=30) is None:
                break
            count += 1
        return count

    def __enter__(self) -> HidrawTransport:
        self.open()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Backend 2: macOS IOKit.framework + CoreFoundation.framework (stdlib ctypes)
# ---------------------------------------------------------------------------


_IOKIT_REPORT_CB = ctypes.CFUNCTYPE(
    None,
    ctypes.c_void_p,                  # context
    ctypes.c_int,                     # result (IOReturn)
    ctypes.c_void_p,                  # sender
    ctypes.c_int,                     # type (IOHIDReportType)
    ctypes.c_uint32,                  # reportID
    ctypes.POINTER(ctypes.c_uint8),   # report
    ctypes.c_long,                    # reportLength (CFIndex)
)


class _MacIOKit:
    """Thin ctypes bindings for CoreFoundation + IOKit HID APIs on macOS."""

    kCFStringEncodingUTF8 = 0x08000100
    kCFNumberSInt32Type = 3
    kIOHIDReportTypeOutput = 1

    def __init__(self) -> None:
        cf_path = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        io_path = "/System/Library/Frameworks/IOKit.framework/IOKit"
        self.cf = ctypes.CDLL(cf_path)
        self.io = ctypes.CDLL(io_path)

        c_vp = ctypes.c_void_p
        c_l = ctypes.c_long
        c_u32 = ctypes.c_uint32
        c_i32 = ctypes.c_int32
        c_u8 = ctypes.c_uint8
        c_u8p = ctypes.POINTER(c_u8)

        # CoreFoundation
        self.cf.CFStringCreateWithCString.argtypes = [c_vp, ctypes.c_char_p, c_u32]
        self.cf.CFStringCreateWithCString.restype = c_vp
        self.cf.CFStringGetCString.argtypes = [c_vp, ctypes.c_char_p, c_l, c_u32]
        self.cf.CFStringGetCString.restype = c_u8
        self.cf.CFNumberCreate.argtypes = [c_vp, c_l, c_vp]
        self.cf.CFNumberCreate.restype = c_vp
        self.cf.CFNumberGetValue.argtypes = [c_vp, c_l, c_vp]
        self.cf.CFNumberGetValue.restype = c_u8
        self.cf.CFDictionaryCreate.argtypes = [
            c_vp, ctypes.POINTER(c_vp), ctypes.POINTER(c_vp), c_l, c_vp, c_vp
        ]
        self.cf.CFDictionaryCreate.restype = c_vp
        self.cf.CFSetGetCount.argtypes = [c_vp]
        self.cf.CFSetGetCount.restype = c_l
        self.cf.CFSetGetValues.argtypes = [c_vp, ctypes.POINTER(c_vp)]
        self.cf.CFSetGetValues.restype = None
        self.cf.CFRelease.argtypes = [c_vp]
        self.cf.CFRelease.restype = None
        self.cf.CFRunLoopGetCurrent.argtypes = []
        self.cf.CFRunLoopGetCurrent.restype = c_vp
        self.cf.CFRunLoopRunInMode.argtypes = [c_vp, ctypes.c_double, c_u8]
        self.cf.CFRunLoopRunInMode.restype = c_i32

        self.kCFTypeDictionaryKeyCallBacks = ctypes.addressof(
            ctypes.c_byte.in_dll(self.cf, "kCFTypeDictionaryKeyCallBacks")
        )
        self.kCFTypeDictionaryValueCallBacks = ctypes.addressof(
            ctypes.c_byte.in_dll(self.cf, "kCFTypeDictionaryValueCallBacks")
        )
        self.kCFRunLoopDefaultMode = c_vp.in_dll(self.cf, "kCFRunLoopDefaultMode").value

        # IOKit HID
        self.io.IOHIDManagerCreate.argtypes = [c_vp, c_u32]
        self.io.IOHIDManagerCreate.restype = c_vp
        self.io.IOHIDManagerSetDeviceMatching.argtypes = [c_vp, c_vp]
        self.io.IOHIDManagerSetDeviceMatching.restype = None
        self.io.IOHIDManagerOpen.argtypes = [c_vp, c_u32]
        self.io.IOHIDManagerOpen.restype = ctypes.c_int
        self.io.IOHIDManagerClose.argtypes = [c_vp, c_u32]
        self.io.IOHIDManagerClose.restype = ctypes.c_int
        self.io.IOHIDManagerCopyDevices.argtypes = [c_vp]
        self.io.IOHIDManagerCopyDevices.restype = c_vp
        self.io.IOHIDDeviceGetProperty.argtypes = [c_vp, c_vp]
        self.io.IOHIDDeviceGetProperty.restype = c_vp
        self.io.IOHIDDeviceOpen.argtypes = [c_vp, c_u32]
        self.io.IOHIDDeviceOpen.restype = ctypes.c_int
        self.io.IOHIDDeviceClose.argtypes = [c_vp, c_u32]
        self.io.IOHIDDeviceClose.restype = ctypes.c_int
        self.io.IOHIDDeviceScheduleWithRunLoop.argtypes = [c_vp, c_vp, c_vp]
        self.io.IOHIDDeviceScheduleWithRunLoop.restype = None
        self.io.IOHIDDeviceUnscheduleFromRunLoop.argtypes = [c_vp, c_vp, c_vp]
        self.io.IOHIDDeviceUnscheduleFromRunLoop.restype = None
        self.io.IOHIDDeviceRegisterInputReportCallback.argtypes = [
            c_vp, c_u8p, c_l, _IOKIT_REPORT_CB, c_vp
        ]
        self.io.IOHIDDeviceRegisterInputReportCallback.restype = None
        self.io.IOHIDDeviceSetReport.argtypes = [c_vp, ctypes.c_int, c_l, c_u8p, c_l]
        self.io.IOHIDDeviceSetReport.restype = ctypes.c_int

    def cf_str(self, s: str) -> int:
        return self.cf.CFStringCreateWithCString(None, s.encode("utf-8"), self.kCFStringEncodingUTF8)

    def cf_int(self, val: int) -> int:
        num = ctypes.c_int32(val)
        return self.cf.CFNumberCreate(None, self.kCFNumberSInt32Type, ctypes.byref(num))

    def cf_dict(self, pairs: dict[str, int]) -> int:
        n = len(pairs)
        keys = (ctypes.c_void_p * n)()
        vals = (ctypes.c_void_p * n)()
        refs: list[int] = []
        for idx, (k, v) in enumerate(pairs.items()):
            ks = self.cf_str(k)
            vs = self.cf_int(v)
            refs.extend((ks, vs))
            keys[idx] = ks
            vals[idx] = vs
        d = self.cf.CFDictionaryCreate(
            None,
            keys,
            vals,
            n,
            self.kCFTypeDictionaryKeyCallBacks,
            self.kCFTypeDictionaryValueCallBacks,
        )
        for ref in refs:
            self.cf.CFRelease(ref)
        return d

    def get_int_prop(self, dev: int, key: str) -> int | None:
        ks = self.cf_str(key)
        try:
            ref = self.io.IOHIDDeviceGetProperty(dev, ks)
            if not ref:
                return None
            out = ctypes.c_int32(0)
            if self.cf.CFNumberGetValue(ref, self.kCFNumberSInt32Type, ctypes.byref(out)):
                return int(out.value)
            return None
        finally:
            self.cf.CFRelease(ks)

    def get_str_prop(self, dev: int, key: str) -> str:
        ks = self.cf_str(key)
        try:
            ref = self.io.IOHIDDeviceGetProperty(dev, ks)
            if not ref:
                return ""
            buf = ctypes.create_string_buffer(256)
            if self.cf.CFStringGetCString(ref, buf, len(buf), self.kCFStringEncodingUTF8):
                return buf.value.decode("utf-8", errors="replace")
            return ""
        finally:
            self.cf.CFRelease(ks)


def discover_iokit_devices(
    vendor_id: int = DEFAULT_VENDOR_ID,
    product_id: int = DEFAULT_PRODUCT_ID,
    usage_page: int | None = VENDOR_USAGE_PAGE,
) -> list[DeviceInfo]:
    kit = _MacIOKit()
    mgr = kit.io.IOHIDManagerCreate(None, 0)
    if not mgr:
        raise GMKError("IOHIDManagerCreate failed")
    try:
        criteria = {"VendorID": vendor_id, "ProductID": product_id}
        if usage_page is not None:
            criteria["PrimaryUsagePage"] = usage_page
        matching = kit.cf_dict(criteria)
        try:
            kit.io.IOHIDManagerSetDeviceMatching(mgr, matching)
        finally:
            kit.cf.CFRelease(matching)

        rc = kit.io.IOHIDManagerOpen(mgr, 0)
        if rc != 0:
            raise GMKError(f"IOHIDManagerOpen failed (IOReturn {rc:#x})")

        dev_set = kit.io.IOHIDManagerCopyDevices(mgr)
        if not dev_set:
            return []
        try:
            count = kit.cf.CFSetGetCount(dev_set)
            if count <= 0:
                return []
            arr = (ctypes.c_void_p * count)()
            kit.cf.CFSetGetValues(dev_set, arr)
            out: list[DeviceInfo] = []
            for i in range(count):
                dev = arr[i]
                up = kit.get_int_prop(dev, "PrimaryUsagePage")
                loc = kit.get_int_prop(dev, "LocationID") or 0
                prod = kit.get_str_prop(dev, "Product") or "GMK Keyboard"
                mfr = kit.get_str_prop(dev, "Manufacturer")
                out.append(
                    DeviceInfo(
                        path=f"iokit://0x{loc:08x}/up=0x{(up or 0):04x}",
                        vendor_id=vendor_id,
                        product_id=product_id,
                        interface=None,
                        usage_page=up,
                        product=prod,
                        manufacturer=mfr,
                        backend="iokit",
                    )
                )
            return out
        finally:
            kit.cf.CFRelease(dev_set)
    finally:
        kit.io.IOHIDManagerClose(mgr, 0)
        kit.cf.CFRelease(mgr)


class IOKitTransport:
    """macOS IOKit HID transport targeting vendor usage page 0xFF1C (no sudo required)."""

    def __init__(
        self,
        vendor_id: int = DEFAULT_VENDOR_ID,
        product_id: int = DEFAULT_PRODUCT_ID,
        usage_page: int = VENDOR_USAGE_PAGE,
        debug: bool = False,
    ):
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.usage_page = usage_page
        self.debug = debug
        self._kit: _MacIOKit | None = None
        self._mgr: int | None = None
        self._dev_set: int | None = None
        self._dev: int | None = None
        self._runloop: int | None = None
        self._in_buf = (ctypes.c_uint8 * 128)()
        self._rx_queue: list[bytes] = []
        self._cb: Any = None
        self.device_info: DeviceInfo | None = None

    def open(self) -> None:
        kit = _MacIOKit()
        self._kit = kit
        mgr = kit.io.IOHIDManagerCreate(None, 0)
        if not mgr:
            raise GMKError("IOHIDManagerCreate failed")
        self._mgr = mgr

        matching = kit.cf_dict({
            "VendorID": self.vendor_id,
            "ProductID": self.product_id,
            "PrimaryUsagePage": self.usage_page,
        })
        try:
            kit.io.IOHIDManagerSetDeviceMatching(mgr, matching)
        finally:
            kit.cf.CFRelease(matching)

        rc = kit.io.IOHIDManagerOpen(mgr, 0)
        if rc != 0:
            self.close()
            raise GMKError(f"IOHIDManagerOpen failed (IOReturn {rc:#x})")

        dev_set = kit.io.IOHIDManagerCopyDevices(mgr)
        if not dev_set or kit.cf.CFSetGetCount(dev_set) <= 0:
            if dev_set:
                kit.cf.CFRelease(dev_set)
            self.close()
            raise DeviceNotFoundError(
                f"No compatible keyboard found (VID 0x{self.vendor_id:04x}, "
                f"PID 0x{self.product_id:04x}, usagePage 0x{self.usage_page:04x})."
            )
        self._dev_set = dev_set

        count = kit.cf.CFSetGetCount(dev_set)
        arr = (ctypes.c_void_p * count)()
        kit.cf.CFSetGetValues(dev_set, arr)
        dev = arr[0]
        self._dev = dev

        rc = kit.io.IOHIDDeviceOpen(dev, 0)
        if rc != 0:
            self.close()
            raise GMKError(f"IOHIDDeviceOpen failed (IOReturn {rc:#x})")

        loc = kit.get_int_prop(dev, "LocationID") or 0
        self.device_info = DeviceInfo(
            path=f"iokit://0x{loc:08x}/up=0x{self.usage_page:04x}",
            vendor_id=self.vendor_id,
            product_id=self.product_id,
            interface=None,
            usage_page=self.usage_page,
            product=kit.get_str_prop(dev, "Product") or "GMK Keyboard",
            manufacturer=kit.get_str_prop(dev, "Manufacturer"),
            backend="iokit",
        )

        def on_report(_ctx: Any, _res: int, _sender: Any, _rtype: int, report_id: int, ptr: Any, length: int) -> None:
            if length <= 0:
                return
            raw = bytes(ptr[:length])
            if length == REPORT_SIZE - 1 and report_id != 0:
                raw = bytes([report_id & 0xFF]) + raw
            if self.debug:
                print(f"  [RX] {raw[:16].hex()}...", file=sys.stderr)
            self._rx_queue.append(raw)

        self._cb = _IOKIT_REPORT_CB(on_report)
        self._runloop = kit.cf.CFRunLoopGetCurrent()
        kit.io.IOHIDDeviceRegisterInputReportCallback(
            dev, self._in_buf, ctypes.sizeof(self._in_buf), self._cb, None
        )
        kit.io.IOHIDDeviceScheduleWithRunLoop(dev, self._runloop, kit.kCFRunLoopDefaultMode)

    def close(self) -> None:
        kit = self._kit
        if kit is not None:
            if self._dev is not None:
                if self._runloop is not None:
                    kit.io.IOHIDDeviceUnscheduleFromRunLoop(
                        self._dev, self._runloop, kit.kCFRunLoopDefaultMode
                    )
                kit.io.IOHIDDeviceClose(self._dev, 0)
                self._dev = None
            if self._dev_set is not None:
                kit.cf.CFRelease(self._dev_set)
                self._dev_set = None
            if self._mgr is not None:
                kit.io.IOHIDManagerClose(self._mgr, 0)
                kit.cf.CFRelease(self._mgr)
                self._mgr = None
        self._runloop = None
        self._cb = None
        self._rx_queue.clear()

    def write(self, data: bytes) -> None:
        if self._kit is None or self._dev is None:
            raise GMKError("Device is not open")
        if len(data) != REPORT_SIZE:
            raise ValueError(f"Expected {REPORT_SIZE}-byte report, got {len(data)}")
        if self.debug:
            print(f"  [TX] {data[:16].hex()}...", file=sys.stderr)
        buf = (ctypes.c_uint8 * REPORT_SIZE).from_buffer_copy(data)
        rc = self._kit.io.IOHIDDeviceSetReport(
            self._dev,
            self._kit.kIOHIDReportTypeOutput,
            data[0],
            buf,
            REPORT_SIZE,
        )
        if rc != 0:
            raise GMKError(f"IOHIDDeviceSetReport failed (IOReturn {rc:#x})")

    def read(self, timeout_ms: int = 150) -> bytes | None:
        if self._rx_queue:
            return self._rx_queue.pop(0)
        if self._kit is None:
            raise GMKError("Device is not open")
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            remaining = max(0.005, min(0.05, deadline - time.monotonic()))
            self._kit.cf.CFRunLoopRunInMode(self._kit.kCFRunLoopDefaultMode, remaining, 1)
            if self._rx_queue:
                return self._rx_queue.pop(0)
        return None

    def drain(self, timeout_ms: int = 200) -> int:
        count = 0
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            if self.read(timeout_ms=30) is None:
                break
            count += 1
        return count

    def __enter__(self) -> IOKitTransport:
        self.open()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Backend 3: Optional libhidapi via ctypes (macOS Homebrew or Linux)
# ---------------------------------------------------------------------------


class _HidDeviceInfoC(ctypes.Structure):
    pass


_HidDeviceInfoC._fields_ = [
    ("path", ctypes.c_char_p),
    ("vendor_id", ctypes.c_ushort),
    ("product_id", ctypes.c_ushort),
    ("serial_number", ctypes.c_wchar_p),
    ("release_number", ctypes.c_ushort),
    ("manufacturer_string", ctypes.c_wchar_p),
    ("product_string", ctypes.c_wchar_p),
    ("usage_page", ctypes.c_ushort),
    ("usage", ctypes.c_ushort),
    ("interface_number", ctypes.c_int),
    ("next", ctypes.POINTER(_HidDeviceInfoC)),
]


def _load_hidapi() -> ctypes.CDLL:
    candidates = [
        "/opt/homebrew/lib/libhidapi.dylib",
        "/usr/local/lib/libhidapi.dylib",
        "libhidapi.dylib",
        "libhidapi-hidraw.so.0",
        "libhidapi-libusb.so.0",
    ]
    found_name = ctypes.util.find_library("hidapi") or ctypes.util.find_library("hidapi-hidraw")
    if found_name:
        candidates.insert(0, found_name)

    for cand in candidates:
        try:
            lib = ctypes.CDLL(cand)
            lib.hid_init.argtypes = []
            lib.hid_init.restype = ctypes.c_int
            lib.hid_enumerate.argtypes = [ctypes.c_ushort, ctypes.c_ushort]
            lib.hid_enumerate.restype = ctypes.POINTER(_HidDeviceInfoC)
            lib.hid_free_enumeration.argtypes = [ctypes.POINTER(_HidDeviceInfoC)]
            lib.hid_free_enumeration.restype = None
            lib.hid_open_path.argtypes = [ctypes.c_char_p]
            lib.hid_open_path.restype = ctypes.c_void_p
            lib.hid_close.argtypes = [ctypes.c_void_p]
            lib.hid_close.restype = None
            lib.hid_write.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
            lib.hid_write.restype = ctypes.c_int
            lib.hid_read_timeout.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
            lib.hid_read_timeout.restype = ctypes.c_int
            lib.hid_init()
            return lib
        except OSError:
            continue
    raise GMKError("libhidapi not found (install via `brew install hidapi` on macOS or libhidapi-hidraw0 on Linux)")


def discover_hidapi_devices(
    vendor_id: int = DEFAULT_VENDOR_ID,
    product_id: int = DEFAULT_PRODUCT_ID,
) -> list[DeviceInfo]:
    lib = _load_hidapi()
    head = lib.hid_enumerate(vendor_id, product_id)
    out: list[DeviceInfo] = []
    try:
        cur = head
        while cur:
            d = cur.contents
            out.append(
                DeviceInfo(
                    path=d.path.decode("utf-8", errors="replace") if d.path else "",
                    vendor_id=d.vendor_id,
                    product_id=d.product_id,
                    interface=d.interface_number if d.interface_number >= 0 else None,
                    usage_page=d.usage_page or None,
                    product=d.product_string or "GMK Keyboard",
                    manufacturer=d.manufacturer_string or "",
                    backend="hidapi",
                )
            )
            cur = d.next
    finally:
        if head:
            lib.hid_free_enumeration(head)
    return out


class HidapiTransport:
    """HID transport backed by libhidapi via ctypes."""

    def __init__(self, path: str, debug: bool = False):
        self.path = path
        self.debug = debug
        self._lib: ctypes.CDLL | None = None
        self._handle: int | None = None

    def open(self) -> None:
        self._lib = _load_hidapi()
        handle = self._lib.hid_open_path(self.path.encode("utf-8"))
        if not handle:
            raise GMKError(f"hid_open_path failed for {self.path}")
        self._handle = handle

    def close(self) -> None:
        if self._lib is not None and self._handle is not None:
            self._lib.hid_close(self._handle)
        self._handle = None

    def write(self, data: bytes) -> None:
        if self._lib is None or self._handle is None:
            raise GMKError("Device is not open")
        if self.debug:
            print(f"  [TX] {data[:16].hex()}...", file=sys.stderr)
        n = self._lib.hid_write(self._handle, data, len(data))
        if n < 0:
            raise GMKError("hid_write failed")

    def read(self, timeout_ms: int = 150) -> bytes | None:
        if self._lib is None or self._handle is None:
            raise GMKError("Device is not open")
        buf = ctypes.create_string_buffer(REPORT_SIZE)
        n = self._lib.hid_read_timeout(self._handle, buf, REPORT_SIZE, timeout_ms)
        if n <= 0:
            return None
        raw = buf.raw[:n]
        if self.debug:
            print(f"  [RX] {raw[:16].hex()}...", file=sys.stderr)
        return raw

    def drain(self, timeout_ms: int = 200) -> int:
        count = 0
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            if self.read(timeout_ms=30) is None:
                break
            count += 1
        return count

    def __enter__(self) -> HidapiTransport:
        self.open()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Mock transport for unit tests
# ---------------------------------------------------------------------------


class MockTransport:
    def __init__(self, initial_config: bytes | None = None):
        self.config = bytearray(initial_config or FACTORY_DEFAULT_CONFIG)
        self.uploaded_chunks: list[tuple[int, bytes]] = []
        self.commands: list[tuple[int, int, bytes]] = []
        self._rx_queue: list[bytes] = []

    def open(self) -> None:
        pass

    def close(self) -> None:
        self._rx_queue.clear()

    def drain(self, timeout_ms: int = 200) -> int:
        n = len(self._rx_queue)
        self._rx_queue.clear()
        return n

    def write(self, data: bytes) -> None:
        if len(data) != REPORT_SIZE:
            raise ValueError("Expected 64-byte report")
        expected = compute_checksum(data)
        actual = data[1] | (data[2] << 8)
        if expected != actual:
            raise ValueError(f"Checksum mismatch: {actual:#x} != {expected:#x}")
        cmd = data[3]
        length = data[4]
        pos = data[5] | (data[6] << 8) | (data[7] << 16)
        payload = bytes(data[8 : 8 + length])
        self.commands.append((cmd, pos, payload))

        resp = bytearray(REPORT_SIZE)
        resp[0] = data[0]
        resp[3] = cmd
        if cmd == 0x05:
            chunk = self.config[pos : pos + length]
            resp[4 : 4 + len(chunk)] = chunk
        elif cmd == 0x06:
            self.config[: len(payload)] = payload
        elif cmd == 0x21:
            self.uploaded_chunks.append((pos, payload))
        chk = compute_checksum(resp)
        resp[1] = chk & 0xFF
        resp[2] = (chk >> 8) & 0xFF
        self._rx_queue.append(bytes(resp))

    def read(self, timeout_ms: int = 150) -> bytes | None:
        return self._rx_queue.pop(0) if self._rx_queue else None

    def __enter__(self) -> MockTransport:
        self.open()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Backend selection
# ---------------------------------------------------------------------------


def select_backend(requested: str) -> str:
    if requested != "auto":
        return requested
    if sys.platform == "darwin":
        return "iokit"
    if sys.platform.startswith("linux"):
        return "hidraw"
    return "hidapi"


def open_transport(
    vendor_id: int = DEFAULT_VENDOR_ID,
    product_id: int = DEFAULT_PRODUCT_ID,
    interface: int = DEFAULT_INTERFACE,
    device_path: str | None = None,
    backend: str = "auto",
    debug: bool = False,
) -> tuple[DeviceInfo, Any]:
    chosen = select_backend(backend)

    if chosen == "iokit":
        tr = IOKitTransport(vendor_id, product_id, VENDOR_USAGE_PAGE, debug=debug)
        info = DeviceInfo(
            path=f"iokit://vid=0x{vendor_id:04x}/pid=0x{product_id:04x}/up=0x{VENDOR_USAGE_PAGE:04x}",
            vendor_id=vendor_id,
            product_id=product_id,
            interface=None,
            usage_page=VENDOR_USAGE_PAGE,
            product="GMK Keyboard",
            manufacturer="",
            backend="iokit",
        )
        return info, tr

    if chosen == "hidraw":
        if device_path:
            info = DeviceInfo(
                path=device_path,
                vendor_id=vendor_id,
                product_id=product_id,
                interface=interface,
                usage_page=VENDOR_USAGE_PAGE,
                product="GMK Keyboard",
                manufacturer="",
                backend="hidraw",
            )
            return info, HidrawTransport(device_path, debug=debug)
        devs = discover_hidraw_devices(vendor_id, product_id)
        if not devs:
            raise DeviceNotFoundError(
                f"No compatible keyboard found (VID 0x{vendor_id:04x}, PID 0x{product_id:04x})."
            )
        selected = (
            next((d for d in devs if d.interface == interface), None)
            or next((d for d in devs if d.usage_page == VENDOR_USAGE_PAGE), None)
            or devs[0]
        )
        return selected, HidrawTransport(selected.path, debug=debug)

    if chosen == "hidapi":
        if device_path:
            info = DeviceInfo(
                path=device_path,
                vendor_id=vendor_id,
                product_id=product_id,
                interface=interface,
                usage_page=VENDOR_USAGE_PAGE,
                product="GMK Keyboard",
                manufacturer="",
                backend="hidapi",
            )
            return info, HidapiTransport(device_path, debug=debug)
        devs = discover_hidapi_devices(vendor_id, product_id)
        if not devs:
            raise DeviceNotFoundError(
                f"No compatible keyboard found (VID 0x{vendor_id:04x}, PID 0x{product_id:04x})."
            )
        selected = (
            next((d for d in devs if d.usage_page == VENDOR_USAGE_PAGE), None)
            or next((d for d in devs if d.interface == interface), None)
            or devs[0]
        )
        return selected, HidapiTransport(selected.path, debug=debug)

    raise GMKError(f"Unsupported backend: {chosen}")


# ---------------------------------------------------------------------------
# Protocol helpers & GMKKeyboard controller
# ---------------------------------------------------------------------------


def compute_checksum(buf: bytes | bytearray) -> int:
    return sum(buf[3:REPORT_SIZE]) & 0xFFFF


def to_bcd(value: int) -> int:
    if not 0 <= value <= 99:
        raise ValueError(f"BCD value out of range (0..99): {value}")
    return ((value // 10) << 4) | (value % 10)


def from_bcd(byte: int) -> int:
    return ((byte >> 4) & 0x0F) * 10 + (byte & 0x0F)


def build_packet(command_id: int, data: bytes = b"", pos: int = 0) -> bytes:
    if not 1 <= command_id <= 0xFF:
        raise ValueError(f"Invalid command ID: {command_id}")
    if len(data) > MAX_PAYLOAD_LEN:
        raise ValueError(f"Payload exceeds {MAX_PAYLOAD_LEN} bytes: {len(data)}")
    buf = bytearray(REPORT_SIZE)
    buf[0] = REPORT_ID
    buf[3] = command_id
    buf[4] = len(data)
    buf[5] = pos & 0xFF
    buf[6] = (pos >> 8) & 0xFF
    buf[7] = (pos >> 16) & 0xFF
    buf[8 : 8 + len(data)] = data
    chk = compute_checksum(buf)
    buf[1] = chk & 0xFF
    buf[2] = (chk >> 8) & 0xFF
    return bytes(buf)


def parse_config(buf: bytes | bytearray) -> dict[str, Any]:
    if len(buf) < CONFIG_SIZE:
        raise GMKError(f"Config buffer too short: {len(buf)} bytes")
    effect_id = buf[1]
    led_mode_id = buf[28]
    led_color_id = buf[32]
    return {
        "underglow": {
            "effect": effect_id,
            "effect_name": UNDERGLOW_EFFECTS[effect_id] if effect_id < len(UNDERGLOW_EFFECTS) else f"unknown({effect_id})",
            "brightness": buf[2],
            "speed": buf[3],
            "orientation": buf[4],
            "rainbow": buf[5],
            "hue": {"red": buf[6], "green": buf[7], "blue": buf[8]},
        },
        "winlock": buf[21],
        "led": {
            "mode": led_mode_id,
            "mode_name": LED_MODES[led_mode_id] if led_mode_id < len(LED_MODES) else f"unknown({led_mode_id})",
            "saturation": buf[29],
            "rainbow": buf[31],
            "color": led_color_id,
            "color_name": LED_COLORS[led_color_id] if led_color_id < len(LED_COLORS) else f"unknown({led_color_id})",
        },
        "show_image": buf[33],
        "slot0_frames": buf[34],
        "time": {
            "second": from_bcd(buf[35]),
            "minute": from_bcd(buf[36]),
            "hour": from_bcd(buf[37]),
            "weekday": buf[38],
            "day": from_bcd(buf[39]),
            "month": from_bcd(buf[40]),
            "year": 2000 + from_bcd(buf[41]),
        },
        "frame_duration": buf[43] | (buf[44] << 8),
        "slot1_frames": buf[46],
        "raw_hex": bytes(buf[:CONFIG_SIZE]).hex(),
    }


def _check_range(name: str, val: int, lo: int, hi: int) -> int:
    if not isinstance(val, int) or isinstance(val, bool) or not (lo <= val <= hi):
        raise ValueError(f"{name} must be an integer between {lo} and {hi}, got {val!r}")
    return val


def apply_config_changes(
    raw_config: bytes | bytearray,
    changes: dict[str, Any],
    now: datetime.datetime | None = None,
) -> bytearray:
    buf = bytearray(raw_config[:CONFIG_SIZE])
    if len(buf) < CONFIG_SIZE:
        buf.extend(bytes(CONFIG_SIZE - len(buf)))

    ug = changes.get("underglow")
    if isinstance(ug, dict):
        if ug.get("effect") is not None:
            buf[1] = _check_range("underglow.effect", int(ug["effect"]), 0, len(UNDERGLOW_EFFECTS) - 1)
        if ug.get("brightness") is not None:
            buf[2] = _check_range("underglow.brightness", int(ug["brightness"]), 0, 9)
        if ug.get("speed") is not None:
            buf[3] = _check_range("underglow.speed", int(ug["speed"]), 0, 9)
        if ug.get("orientation") is not None:
            buf[4] = _check_range("underglow.orientation", int(ug["orientation"]), 0, 1)
        if ug.get("rainbow") is not None:
            buf[5] = 1 if ug["rainbow"] else 0
        hue = ug.get("hue")
        if isinstance(hue, dict):
            if hue.get("red") is not None:
                buf[6] = _check_range("underglow.hue.red", int(hue["red"]), 0, 255)
            if hue.get("green") is not None:
                buf[7] = _check_range("underglow.hue.green", int(hue["green"]), 0, 255)
            if hue.get("blue") is not None:
                buf[8] = _check_range("underglow.hue.blue", int(hue["blue"]), 0, 255)

    if changes.get("winlock") is not None:
        buf[21] = 1 if changes["winlock"] else 0

    led = changes.get("led")
    if isinstance(led, dict):
        if led.get("mode") is not None:
            buf[28] = _check_range("led.mode", int(led["mode"]), 0, len(LED_MODES) - 1)
        if led.get("saturation") is not None:
            buf[29] = _check_range("led.saturation", int(led["saturation"]), 0, 9)
        if led.get("rainbow") is not None:
            buf[31] = 1 if led["rainbow"] else 0
        if led.get("color") is not None:
            buf[32] = _check_range("led.color", int(led["color"]), 0, len(LED_COLORS) - 1)

    if changes.get("show_image") is not None:
        buf[33] = _check_range("show_image", int(changes["show_image"]), 0, 2)
    if changes.get("slot0_frames") is not None:
        buf[34] = _check_range("slot0_frames", int(changes["slot0_frames"]), 0, PROTOCOL_MAX_FRAMES)
    if changes.get("slot1_frames") is not None:
        buf[46] = _check_range("slot1_frames", int(changes["slot1_frames"]), 0, PROTOCOL_MAX_FRAMES)

    if changes.get("time"):
        dt = now or datetime.datetime.now()
        buf[35] = to_bcd(dt.second)
        buf[36] = to_bcd(dt.minute)
        buf[37] = to_bcd(dt.hour)
        buf[38] = dt.isoweekday() % 7
        buf[39] = to_bcd(dt.day)
        buf[40] = to_bcd(dt.month)
        buf[41] = to_bcd(dt.year % 100)

    if changes.get("frame_duration") is not None:
        ms = max(MIN_FRAME_DELAY_MS, min(int(changes["frame_duration"]), MAX_FRAME_DELAY_MS))
        buf[43] = ms & 0xFF
        buf[44] = (ms >> 8) & 0xFF

    return buf


class GMKKeyboard:
    def __init__(self, transport: Any, commit_delay: float = 0.1):
        self.transport = transport
        self.commit_delay = commit_delay

    def send_command(
        self,
        command_id: int,
        data: bytes = b"",
        pos: int = 0,
        timeout_s: float = 30.0,
    ) -> bytes:
        if command_id == 0x02 and self.commit_delay > 0:
            time.sleep(self.commit_delay)
        self.transport.write(build_packet(command_id, data, pos))

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            remaining_ms = max(50, min(5000, int((deadline - time.monotonic()) * 1000)))
            resp = self.transport.read(timeout_ms=remaining_ms)
            if resp is None:
                time.sleep(0.005)
                continue
            if len(resp) >= 4 and resp[3] == command_id:
                return resp[4:]
        raise GMKError(f"Timed out waiting for response to command 0x{command_id:02x}")

    def read_config_raw(self) -> bytearray:
        self.send_command(0x01)
        for i in range(9):
            self.send_command(0x03, bytes(4), pos=i * 4)
        self.send_command(0x03, bytes(1), pos=36)
        self.send_command(0x02)

        buf = bytearray(CONFIG_SIZE)
        for i in range(12):
            pos = i * 4
            chunk = self.send_command(0x05, bytes(4), pos=pos)
            if len(chunk) < 4:
                raise GMKError(f"Short config read at offset {pos}")
            buf[pos : pos + 4] = chunk[:4]
        return buf

    def read_config(self) -> dict[str, Any]:
        return parse_config(self.read_config_raw())

    def write_config_raw(self, config: bytes | bytearray) -> None:
        if len(config) != CONFIG_SIZE:
            raise ValueError(f"Config must be {CONFIG_SIZE} bytes, got {len(config)}")
        self.send_command(0x01)
        self.send_command(0x06, bytes(config), pos=0)
        self.send_command(0x02)

    def update_config(
        self,
        changes: dict[str, Any],
        now: datetime.datetime | None = None,
    ) -> dict[str, Any]:
        current = self.read_config_raw()
        updated = apply_config_changes(current, changes, now=now)
        self.write_config_raw(updated)
        return parse_config(updated)

    def sync_time(self, now: datetime.datetime | None = None) -> dict[str, Any]:
        return self.update_config({"time": True}, now=now)

    def set_slot(self, slot: int) -> dict[str, Any]:
        return self.update_config({"show_image": slot})

    def upload_frames(
        self,
        slot0_frames: list[bytes] | None = None,
        slot1_frames: list[bytes] | None = None,
        show_slot: int | None = None,
        frame_duration: int | None = None,
        max_frames: int = DEFAULT_MAX_FRAMES,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        if not slot0_frames and not slot1_frames:
            raise GMKError("Provide at least one image for slot 0 or slot 1")
        s0 = list(slot0_frames) if slot0_frames else [bytes(FRAME_PADDED_BYTES)]
        s1 = list(slot1_frames) if slot1_frames else [bytes(FRAME_PADDED_BYTES)]
        if len(s0) + len(s1) > max_frames:
            raise GMKError(f"Total frame count ({len(s0) + len(s1)}) exceeds limit of {max_frames}")

        current = self.read_config_raw()
        self.transport.drain(200)

        if show_slot is None:
            show_slot = 1 if slot0_frames else 2
        changes: dict[str, Any] = {
            "show_image": show_slot,
            "slot0_frames": len(s0) if slot0_frames else current[34],
            "slot1_frames": len(s1) if slot1_frames else current[46],
            "time": True,
        }
        if frame_duration is not None:
            changes["frame_duration"] = frame_duration
        elif len(s0) + len(s1) > 2:
            changes["frame_duration"] = DEFAULT_FRAME_DELAY_MS

        updated = apply_config_changes(current, changes)
        self.write_config_raw(updated)

        payload = b"".join((*s0, *s1))
        total = len(payload)

        self.send_command(0x23)
        self.send_command(0x01)
        pos = 0
        while pos < total:
            end = min(pos + MAX_PAYLOAD_LEN, total)
            self.send_command(0x21, payload[pos:end], pos=pos)
            pos = end
            if progress_cb is not None:
                progress_cb(pos, total)
        self.send_command(0x02)
        return parse_config(updated)

    def reset(self, now: datetime.datetime | None = None) -> dict[str, Any]:
        updated = apply_config_changes(
            FACTORY_DEFAULT_CONFIG,
            {
                "time": True,
                "frame_duration": DEFAULT_FRAME_DELAY_MS,
                "slot0_frames": 0,
                "slot1_frames": 0,
                "show_image": 0,
            },
            now=now,
        )
        self.write_config_raw(updated)
        self.send_command(0x23)
        self.send_command(0x01)
        self.send_command(0x02)
        return parse_config(updated)


# ---------------------------------------------------------------------------
# Optional Pillow image/GIF encoding (only imported by CLI `upload`)
# ---------------------------------------------------------------------------


def encode_rgb_bytes_to_rgb565(rgb_bytes: bytes) -> bytes:
    expected = DISPLAY_WIDTH * DISPLAY_HEIGHT * 3
    if len(rgb_bytes) != expected:
        raise ValueError(f"Expected {expected} RGB bytes, got {len(rgb_bytes)}")
    out = bytearray(FRAME_PADDED_BYTES)
    dst = 0
    for src in range(0, expected, 3):
        val = ((rgb_bytes[src] & 0xF8) << 8) | ((rgb_bytes[src + 1] & 0xFC) << 3) | (rgb_bytes[src + 2] >> 3)
        out[dst] = val >> 8
        out[dst + 1] = val & 0xFF
        dst += 2
    return bytes(out)


def load_image_frames(source: str | Path | bytes, fit: str = "cover") -> list[bytes]:
    try:
        from PIL import Image, ImageOps  # type: ignore
    except ImportError as exc:
        raise GMKError(
            "Pillow is required for CLI image uploads (or use the WebHID web UI with zero installs)."
        ) from exc

    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
    target = (DISPLAY_WIDTH, DISPLAY_HEIGHT)
    stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    frames: list[bytes] = []

    with Image.open(stream) as img:
        for i in range(getattr(img, "n_frames", 1)):
            img.seek(i)
            frame = img.copy()
            if frame.width == 0 or frame.height == 0:
                continue
            if frame.mode in ("RGBA", "LA") or (frame.mode == "P" and "transparency" in frame.info):
                rgba = frame.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
                rgb = Image.alpha_composite(bg, rgba).convert("RGB")
            else:
                rgb = frame.convert("RGB")

            if fit == "cover":
                fitted = ImageOps.fit(rgb, target, method=resample)
            elif fit == "contain":
                fitted = ImageOps.pad(rgb, target, method=resample, color=(0, 0, 0))
            elif fit == "stretch":
                fitted = rgb.resize(target, resample)
            else:
                raise ValueError(f"Unsupported fit mode: {fit!r}")
            frames.append(encode_rgb_bytes_to_rgb565(fitted.tobytes()))

    if not frames:
        raise GMKError("No valid image frames could be decoded")
    return frames


def truncate_slot_frames(
    slot0: list[bytes] | None,
    slot1: list[bytes] | None,
    max_frames: int = DEFAULT_MAX_FRAMES,
) -> tuple[list[bytes] | None, list[bytes] | None, list[str]]:
    warnings: list[str] = []
    c0 = len(slot0) if slot0 else 1
    c1 = len(slot1) if slot1 else 1
    if c0 + c1 <= max_frames:
        return slot0, slot1, warnings

    half = max_frames // 2
    if slot0 and slot1:
        t0 = min(len(slot0), half)
        t1 = min(len(slot1), max_frames - t0)
        if t0 + t1 < max_frames and len(slot0) > t0:
            t0 = min(len(slot0), max_frames - t1)
    elif slot0:
        t0 = min(len(slot0), max_frames - 1)
        t1 = 1
    else:
        t0 = 1
        t1 = min(len(slot1 or []), max_frames - 1)

    if slot0 and len(slot0) > t0:
        warnings.append(f"Truncated slot 0 from {len(slot0)} to {t0} frames (limit: {max_frames})")
        slot0 = slot0[:t0]
    if slot1 and len(slot1) > t1:
        warnings.append(f"Truncated slot 1 from {len(slot1)} to {t1} frames (limit: {max_frames})")
        slot1 = slot1[:t1]
    return slot0, slot1, warnings


# ---------------------------------------------------------------------------
# CLI subcommands
# ---------------------------------------------------------------------------


def _parse_int_auto(value: str) -> int:
    return int(value, 0)


def _parse_bool(value: str) -> int:
    low = value.strip().lower()
    if low in ("1", "true", "yes", "on"):
        return 1
    if low in ("0", "false", "no", "off"):
        return 0
    raise argparse.ArgumentTypeError(f"Expected true/false or 1/0, got {value!r}")


def _parse_named_or_int(value: str, table: list[str], label: str) -> int:
    low = value.strip().lower().replace("_", "-")
    if low in table:
        return table.index(low)
    try:
        idx = int(low, 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid {label} {value!r}. Choose 0..{len(table) - 1} or: {', '.join(table)}"
        ) from exc
    if not 0 <= idx < len(table):
        raise argparse.ArgumentTypeError(f"{label} out of range (0..{len(table) - 1}): {idx}")
    return idx


def _parse_slot(value: str) -> int:
    low = value.strip().lower()
    if low not in DISPLAY_SLOTS:
        raise argparse.ArgumentTypeError("Slot must be clock (0), slot0 (1), or slot1 (2)")
    return DISPLAY_SLOTS[low]


def _parse_hex_color(value: str) -> tuple[int, int, int]:
    cleaned = value.strip().lstrip("#")
    if len(cleaned) != 6:
        raise argparse.ArgumentTypeError(f"Expected 6-digit hex color like ff8800, got {value!r}")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def cmd_info(args: argparse.Namespace) -> int:
    backend = select_backend(args.backend)
    if backend == "iokit":
        devices = discover_iokit_devices(args.vid, args.pid)
    elif backend == "hidraw":
        devices = discover_hidraw_devices(args.vid, args.pid)
    else:
        devices = discover_hidapi_devices(args.vid, args.pid)

    if args.json:
        print(json.dumps([d.to_dict() for d in devices], indent=2))
        return 0 if devices else 1
    if not devices:
        print(f"No devices found via {backend} for VID 0x{args.vid:04x} PID 0x{args.pid:04x}.")
        return 1
    for d in devices:
        up = f"0x{d.usage_page:04x}" if d.usage_page is not None else "-"
        print(f"{d.path}  backend={d.backend} if={d.interface} usagePage={up}  {d.product}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    info, transport = open_transport(args.vid, args.pid, args.interface, args.device, args.backend, args.debug)
    with transport:
        if getattr(transport, "device_info", None):
            info = transport.device_info
        cfg = GMKKeyboard(transport).read_config()
    if args.json:
        print(json.dumps({"device": info.to_dict(), "config": cfg}, indent=2))
        return 0
    ug = cfg["underglow"]
    led = cfg["led"]
    t = cfg["time"]
    slot_names = {0: "clock", 1: "slot0", 2: "slot1"}
    print(f"Device:     {info.product} ({info.path})")
    print(
        f"Underglow:  effect={ug['effect']} ({ug['effect_name']}) "
        f"brightness={ug['brightness']} speed={ug['speed']} "
        f"rainbow={ug['rainbow']} orientation={ug['orientation']} "
        f"rgb=({ug['hue']['red']},{ug['hue']['green']},{ug['hue']['blue']})"
    )
    print(
        f"LED:        mode={led['mode']} ({led['mode_name']}) "
        f"color={led['color']} ({led['color_name']}) "
        f"saturation={led['saturation']} rainbow={led['rainbow']}"
    )
    print(f"Winlock:    {cfg['winlock']}")
    print(
        f"Display:    showing={slot_names.get(cfg['show_image'], cfg['show_image'])} "
        f"slot0_frames={cfg['slot0_frames']} slot1_frames={cfg['slot1_frames']} "
        f"delay={cfg['frame_duration']}ms"
    )
    print(
        f"Clock:      {t['year']:04d}-{t['month']:02d}-{t['day']:02d} "
        f"{t['hour']:02d}:{t['minute']:02d}:{t['second']:02d}"
    )
    return 0


def cmd_timesync(args: argparse.Namespace) -> int:
    try:
        _, transport = open_transport(args.vid, args.pid, args.interface, args.device, args.backend, args.debug)
        with transport:
            cfg = GMKKeyboard(transport).sync_time()
    except DeviceNotFoundError:
        if args.if_connected:
            return 0
        raise
    if not args.quiet:
        t = cfg["time"]
        print(
            f"Time synced: {t['year']:04d}-{t['month']:02d}-{t['day']:02d} "
            f"{t['hour']:02d}:{t['minute']:02d}:{t['second']:02d}"
        )
    return 0


def cmd_slot(args: argparse.Namespace) -> int:
    _, transport = open_transport(args.vid, args.pid, args.interface, args.device, args.backend, args.debug)
    with transport:
        GMKKeyboard(transport).set_slot(args.slot)
    print(f"Display switched to {['clock', 'slot0', 'slot1'][args.slot]}.")
    return 0


def cmd_lights(args: argparse.Namespace) -> int:
    changes: dict[str, Any] = {}
    ug: dict[str, Any] = {}
    hue: dict[str, int] = {}
    if args.effect is not None:
        ug["effect"] = args.effect
    if args.brightness is not None:
        ug["brightness"] = args.brightness
    if args.speed is not None:
        ug["speed"] = args.speed
    if args.orientation is not None:
        ug["orientation"] = args.orientation
    if args.rainbow is not None:
        ug["rainbow"] = args.rainbow
    if args.color is not None:
        hue["red"], hue["green"], hue["blue"] = args.color
    if args.red is not None:
        hue["red"] = args.red
    if args.green is not None:
        hue["green"] = args.green
    if args.blue is not None:
        hue["blue"] = args.blue
    if hue:
        ug["hue"] = hue
    if ug:
        changes["underglow"] = ug

    led: dict[str, Any] = {}
    if args.led_mode is not None:
        led["mode"] = args.led_mode
    if args.led_color is not None:
        led["color"] = args.led_color
    if args.led_saturation is not None:
        led["saturation"] = args.led_saturation
    if args.led_rainbow is not None:
        led["rainbow"] = args.led_rainbow
    if led:
        changes["led"] = led

    if args.winlock is not None:
        changes["winlock"] = args.winlock
    if args.show is not None:
        changes["show_image"] = args.show
    if not changes:
        raise GMKError("No lighting options specified. Run with --help to see available flags.")

    _, transport = open_transport(args.vid, args.pid, args.interface, args.device, args.backend, args.debug)
    with transport:
        GMKKeyboard(transport).update_config(changes)
    print("Lighting updated.")
    return 0


def cmd_preset(args: argparse.Namespace) -> int:
    presets = dict(BUILTIN_PRESETS)
    if args.file:
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        loaded = data.get("presets", data)
        presets = {}
        for name, entry in loaded.items():
            cfg = dict(entry.get("config", entry))
            if "showImage" in cfg and "show_image" not in cfg:
                cfg["show_image"] = cfg.pop("showImage")
            presets[name] = {"description": entry.get("description", ""), "config": cfg}

    if args.list or not args.name:
        for name, entry in presets.items():
            print(f"{name:14s} {entry['description']}")
        return 0

    if args.name not in presets:
        raise GMKError(f"Unknown preset {args.name!r}. Use --list to view available presets.")

    _, transport = open_transport(args.vid, args.pid, args.interface, args.device, args.backend, args.debug)
    with transport:
        GMKKeyboard(transport).update_config(presets[args.name]["config"])
    print(f"Preset {args.name!r} applied.")
    return 0


def cmd_upload(args: argparse.Namespace) -> int:
    if not args.slot0 and not args.slot1:
        raise GMKError("Provide --slot0 and/or --slot1")
    s0 = load_image_frames(args.slot0, fit=args.fit) if args.slot0 else None
    s1 = load_image_frames(args.slot1, fit=args.fit) if args.slot1 else None
    s0, s1, warnings = truncate_slot_frames(s0, s1, max_frames=args.max_frames)
    for w in warnings:
        print(f"Warning: {w}", file=sys.stderr)

    last_pct = -1

    def on_progress(sent: int, total: int) -> None:
        nonlocal last_pct
        pct = (sent * 100) // total
        if pct != last_pct:
            print(f"\rUploading: {pct:3d}%", end="", flush=True)
            last_pct = pct

    _, transport = open_transport(args.vid, args.pid, args.interface, args.device, args.backend, args.debug)
    with transport:
        GMKKeyboard(transport).upload_frames(
            slot0_frames=s0,
            slot1_frames=s1,
            show_slot=args.show,
            frame_duration=args.ms,
            max_frames=args.max_frames,
            progress_cb=on_progress,
        )
    print("\nUpload complete.")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    _, transport = open_transport(args.vid, args.pid, args.interface, args.device, args.backend, args.debug)
    with transport:
        GMKKeyboard(transport).reset()
    print("Keyboard configuration reset to defaults.")
    return 0


def _to_web_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Convert parse_config() dict to the camelCase format expected by app.js."""
    ug = cfg["underglow"]
    led = cfg["led"]
    return {
        "underglow": {
            "effect": ug["effect"],
            "effectName": ug["effect_name"],
            "brightness": ug["brightness"],
            "speed": ug["speed"],
            "orientation": ug["orientation"],
            "rainbow": ug["rainbow"],
            "hue": ug["hue"],
        },
        "winlock": cfg["winlock"],
        "led": {
            "mode": led["mode"],
            "modeName": led["mode_name"],
            "saturation": led["saturation"],
            "rainbow": led["rainbow"],
            "color": led["color"],
            "colorName": led["color_name"],
        },
        "showImage": cfg["show_image"],
        "slot0Frames": cfg["slot0_frames"],
        "time": cfg["time"],
        "frameDuration": cfg["frame_duration"],
        "slot1Frames": cfg["slot1_frames"],
        "rawHex": cfg["raw_hex"],
    }


def _normalize_web_changes(changes: dict[str, Any]) -> dict[str, Any]:
    out = dict(changes)
    for src, dst in (
        ("showImage", "show_image"),
        ("slot0Frames", "slot0_frames"),
        ("slot1Frames", "slot1_frames"),
        ("frameDuration", "frame_duration"),
    ):
        if src in out and dst not in out:
            out[dst] = out.pop(src)
    return out


class WebBridgeState:
    """Thread-safe local HID bridge so Firefox, Safari, and any browser can use the web UI."""

    def __init__(
        self,
        vendor_id: int = DEFAULT_VENDOR_ID,
        product_id: int = DEFAULT_PRODUCT_ID,
        interface: int = DEFAULT_INTERFACE,
        device_path: str | None = None,
        backend: str = "auto",
        debug: bool = False,
        demo: bool = False,
        max_frames: int = DEFAULT_MAX_FRAMES,
    ):
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.interface = interface
        self.device_path = device_path
        self.backend = backend
        self.debug = debug
        self.demo = demo
        self.max_frames = max_frames
        self._lock = threading.Lock()
        self.upload_progress: dict[str, Any] = {"active": False, "sent": 0, "total": 0}
        self._demo_transport = MockTransport() if demo else None
        if self._demo_transport is not None:
            self._demo_transport.config = apply_config_changes(
                FACTORY_DEFAULT_CONFIG,
                {
                    "underglow": {
                        "effect": 5, "brightness": 6, "speed": 4,
                        "orientation": 1, "rainbow": 0,
                        "hue": {"red": 0, "green": 200, "blue": 255},
                    },
                    "led": {"mode": 3, "saturation": 6, "rainbow": 0, "color": 4},
                    "show_image": 0,
                    "slot0_frames": 1,
                    "slot1_frames": 1,
                    "time": True,
                },
            )

    def _run_with_keyboard(
        self,
        fn: Callable[[DeviceInfo, GMKKeyboard], Any],
        vid: int | None = None,
        pid: int | None = None,
    ) -> Any:
        use_vid = vid if vid is not None else self.vendor_id
        use_pid = pid if pid is not None else self.product_id
        with self._lock:
            if self.demo and self._demo_transport is not None:
                info = DeviceInfo(
                    path="demo://mock",
                    vendor_id=use_vid,
                    product_id=use_pid,
                    interface=self.interface,
                    usage_page=VENDOR_USAGE_PAGE,
                    product="GMK104 / GMK87 (demo)",
                    manufacturer="Zuoya",
                    backend="demo",
                )
                with self._demo_transport as tr:
                    return fn(info, GMKKeyboard(tr, commit_delay=0.0))

            info, tr = open_transport(
                use_vid, use_pid, self.interface, self.device_path, self.backend, self.debug
            )
            with tr:
                if getattr(tr, "device_info", None):
                    info = tr.device_info
                return fn(info, GMKKeyboard(tr))

    def get_status(self, vid: int | None = None, pid: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "bridge": True,
            "version": VERSION,
            "demo": self.demo,
            "backend": "demo" if self.demo else select_backend(self.backend),
        }
        try:
            info, cfg = self._run_with_keyboard(lambda i, k: (i, k.read_config()), vid=vid, pid=pid)
            payload["connected"] = True
            payload["device"] = {
                "product": info.product,
                "vendorId": f"0x{info.vendor_id:04x}",
                "productId": f"0x{info.product_id:04x}",
                "path": info.path,
                "backend": info.backend,
            }
            payload["config"] = _to_web_config(cfg)
        except GMKError as exc:
            payload["connected"] = False
            payload["device"] = None
            payload["config"] = None
            payload["deviceError"] = str(exc)
        return payload

    def set_lighting(self, changes: dict[str, Any], vid: int | None = None, pid: int | None = None) -> dict[str, Any]:
        norm = _normalize_web_changes(changes)
        cfg = self._run_with_keyboard(lambda _, k: k.update_config(norm), vid=vid, pid=pid)
        return {"config": _to_web_config(cfg)}

    def apply_preset(self, name: str, vid: int | None = None, pid: int | None = None) -> dict[str, Any]:
        if name not in BUILTIN_PRESETS:
            raise GMKError(f"Unknown preset: {name}")
        cfg = self._run_with_keyboard(
            lambda _, k: k.update_config(BUILTIN_PRESETS[name]["config"]), vid=vid, pid=pid
        )
        return {"config": _to_web_config(cfg)}

    def set_slot(self, slot: int, vid: int | None = None, pid: int | None = None) -> dict[str, Any]:
        cfg = self._run_with_keyboard(lambda _, k: k.set_slot(slot), vid=vid, pid=pid)
        return {"config": _to_web_config(cfg)}

    def sync_time(self, vid: int | None = None, pid: int | None = None) -> dict[str, Any]:
        cfg = self._run_with_keyboard(lambda _, k: k.sync_time(), vid=vid, pid=pid)
        return {"config": _to_web_config(cfg)}

    def reset(self, vid: int | None = None, pid: int | None = None) -> dict[str, Any]:
        cfg = self._run_with_keyboard(lambda _, k: k.reset(), vid=vid, pid=pid)
        return {"config": _to_web_config(cfg)}

    def _upload_with_progress(
        self,
        s0: list[bytes] | None,
        s1: list[bytes] | None,
        frame_duration: int | None,
        show_slot: int | None,
        vid: int | None,
        pid: int | None,
    ) -> dict[str, Any]:
        s0, s1, warnings = truncate_slot_frames(s0, s1, max_frames=self.max_frames)
        total_frames = (len(s0) if s0 else 1) + (len(s1) if s1 else 1)
        self.upload_progress = {"active": True, "sent": 0, "total": total_frames * FRAME_PADDED_BYTES}

        def on_progress(sent: int, total: int) -> None:
            self.upload_progress = {"active": True, "sent": sent, "total": total}

        try:
            cfg = self._run_with_keyboard(
                lambda _, k: k.upload_frames(
                    slot0_frames=s0,
                    slot1_frames=s1,
                    show_slot=show_slot,
                    frame_duration=frame_duration,
                    max_frames=self.max_frames,
                    progress_cb=on_progress,
                ),
                vid=vid,
                pid=pid,
            )
        finally:
            self.upload_progress["active"] = False
        return {"config": _to_web_config(cfg), "warnings": warnings}

    def upload_encoded_frames(
        self,
        slot0_frames_b64: list[str] | None,
        slot1_frames_b64: list[str] | None,
        frame_duration: int | None = None,
        show_slot: int | None = None,
        vid: int | None = None,
        pid: int | None = None,
    ) -> dict[str, Any]:
        def decode_list(items: list[str] | None) -> list[bytes] | None:
            if not items:
                return None
            out: list[bytes] = []
            for item in items:
                raw = base64.b64decode(item)
                if len(raw) != FRAME_PADDED_BYTES:
                    raise ValueError(f"Expected {FRAME_PADDED_BYTES}-byte RGB565 frame, got {len(raw)}")
                out.append(raw)
            return out

        return self._upload_with_progress(
            decode_list(slot0_frames_b64),
            decode_list(slot1_frames_b64),
            frame_duration,
            show_slot,
            vid,
            pid,
        )

    def upload_raw_images(
        self,
        slot0_b64: str | None,
        slot1_b64: str | None,
        fit: str = "cover",
        frame_duration: int | None = None,
        show_slot: int | None = None,
        vid: int | None = None,
        pid: int | None = None,
    ) -> dict[str, Any]:
        s0 = load_image_frames(base64.b64decode(slot0_b64), fit=fit) if slot0_b64 else None
        s1 = load_image_frames(base64.b64decode(slot1_b64), fit=fit) if slot1_b64 else None
        return self._upload_with_progress(s0, s1, frame_duration, show_slot, vid, pid)


def _parse_optional_hex(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    return int(str(value), 16)


def make_web_server(
    host: str,
    port: int,
    web_root: Path,
    state: WebBridgeState,
) -> socketserver.ThreadingTCPServer:
    max_body_bytes = 24 * 1024 * 1024  # 24 MiB cap for multi-frame uploads
    allowed_origins = {"127.0.0.1", "localhost", "::1"}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, directory=str(web_root), **kwargs)

        def log_message(self, fmt: str, *args: Any) -> None:
            if state.debug:
                super().log_message(fmt, *args)

        def _send_json(self, code: int, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _check_origin(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin:
                return True
            parsed = urllib.parse.urlparse(origin)
            return parsed.hostname in allowed_origins

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > max_body_bytes:
                raise GMKError("Request body too large")
            if length == 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/status":
                qs = urllib.parse.parse_qs(parsed.query)
                try:
                    vid = _parse_optional_hex(qs.get("vid", [None])[0])
                    pid = _parse_optional_hex(qs.get("pid", [None])[0])
                except ValueError as exc:
                    self._send_json(400, {"error": f"Invalid VID/PID: {exc}"})
                    return
                self._send_json(200, state.get_status(vid=vid, pid=pid))
                return
            if parsed.path == "/api/upload-progress":
                self._send_json(200, state.upload_progress)
                return
            if parsed.path.startswith("/api/"):
                self._send_json(404, {"error": "Not found"})
                return
            super().do_GET()

        def do_POST(self) -> None:
            if not self._check_origin():
                self._send_json(403, {"error": "Cross-origin requests are not allowed"})
                return
            path = urllib.parse.urlparse(self.path).path
            try:
                body = self._read_json()
                vid = _parse_optional_hex(body.pop("vid", None))
                pid = _parse_optional_hex(body.pop("pid", None))
                if path == "/api/lighting":
                    self._send_json(200, state.set_lighting(body, vid=vid, pid=pid))
                elif path == "/api/preset":
                    self._send_json(200, state.apply_preset(str(body.get("name", "")), vid=vid, pid=pid))
                elif path == "/api/slot":
                    self._send_json(200, state.set_slot(int(body["slot"]), vid=vid, pid=pid))
                elif path == "/api/timesync":
                    self._send_json(200, state.sync_time(vid=vid, pid=pid))
                elif path == "/api/reset":
                    self._send_json(200, state.reset(vid=vid, pid=pid))
                elif path == "/api/upload-frames":
                    self._send_json(
                        200,
                        state.upload_encoded_frames(
                            slot0_frames_b64=body.get("slot0FramesB64"),
                            slot1_frames_b64=body.get("slot1FramesB64"),
                            frame_duration=body.get("frameDuration"),
                            show_slot=body.get("showSlot"),
                            vid=vid,
                            pid=pid,
                        ),
                    )
                elif path == "/api/upload":
                    self._send_json(
                        200,
                        state.upload_raw_images(
                            slot0_b64=body.get("slot0B64"),
                            slot1_b64=body.get("slot1B64"),
                            fit=str(body.get("fit", "cover")),
                            frame_duration=body.get("frameDuration"),
                            show_slot=body.get("showSlot"),
                            vid=vid,
                            pid=pid,
                        ),
                    )
                else:
                    self._send_json(404, {"error": "Not found"})
            except (GMKError, ValueError, KeyError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:  # pragma: no cover
                self._send_json(500, {"error": str(exc)})

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    return Server((host, port), Handler)


def cmd_web(args: argparse.Namespace) -> int:
    web_root = Path(__file__).resolve().parent
    state = WebBridgeState(
        vendor_id=args.vid,
        product_id=args.pid,
        interface=args.interface,
        device_path=args.device,
        backend=args.backend,
        debug=args.debug,
        demo=args.demo,
        max_frames=args.max_frames,
    )
    with make_web_server(args.host, args.port, web_root, state) as server:
        port = server.server_address[1]
        url = f"http://{args.host}:{port}/"
        print(f"Serving gmkctl web UI (local bridge) on {url}" + (" (demo mode)" if args.demo else ""))
        print("Works in Firefox, Safari, Chrome, and Edge. Press Ctrl+C to stop.")
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gmkctl",
        description="CLI for Zuoya GMK keyboards (GMK87, GMK104, and compatible models) on macOS and Linux.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    parser.add_argument("--backend", choices=["auto", "iokit", "hidraw", "hidapi"], default="auto",
                        help="HID backend (default: auto -> iokit on macOS, hidraw on Linux)")
    parser.add_argument("--device", help="Explicit HID device path (hidraw/hidapi backends)")
    parser.add_argument("--vid", type=_parse_int_auto, default=DEFAULT_VENDOR_ID, help="USB vendor ID (default: 0x320f)")
    parser.add_argument("--pid", type=_parse_int_auto, default=DEFAULT_PRODUCT_ID, help="USB product ID (default: 0x5055)")
    parser.add_argument("--interface", type=int, default=DEFAULT_INTERFACE, help="USB interface number (default: 3)")
    parser.add_argument("--debug", action="store_true", help="Log raw HID packets to stderr")

    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="List detected compatible HID devices")
    p_info.add_argument("--json", action="store_true", help="Output JSON")
    p_info.set_defaults(func=cmd_info)

    p_status = sub.add_parser("status", help="Read current keyboard configuration")
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_status.set_defaults(func=cmd_status)

    p_ts = sub.add_parser("timesync", help="Sync system date and time to the keyboard clock")
    p_ts.add_argument("--if-connected", action="store_true",
                      help="Exit 0 silently if the keyboard is not connected (useful for launchd/cron)")
    p_ts.add_argument("--quiet", "-q", action="store_true", help="Suppress output on success")
    p_ts.set_defaults(func=cmd_timesync)

    p_slot = sub.add_parser("slot", help="Switch active display slot (clock, slot0, slot1)")
    p_slot.add_argument("slot", type=_parse_slot, help="Target slot: clock (0), slot0 (1), or slot1 (2)")
    p_slot.set_defaults(func=cmd_slot)

    p_lights = sub.add_parser("lights", help="Configure underglow RGB, indicator LED, and winlock")
    p_lights.add_argument("--effect", type=lambda v: _parse_named_or_int(v, UNDERGLOW_EFFECTS, "effect"))
    p_lights.add_argument("--brightness", type=int, help="0-9")
    p_lights.add_argument("--speed", type=int, help="0 (fast) - 9 (slow)")
    p_lights.add_argument("--orientation", type=int, choices=[0, 1])
    p_lights.add_argument("--rainbow", type=_parse_bool)
    p_lights.add_argument("--color", type=_parse_hex_color, help="Hex RGB color (e.g. 00ccff)")
    p_lights.add_argument("--red", type=int)
    p_lights.add_argument("--green", type=int)
    p_lights.add_argument("--blue", type=int)
    p_lights.add_argument("--led-mode", type=lambda v: _parse_named_or_int(v, LED_MODES, "led-mode"))
    p_lights.add_argument("--led-color", type=lambda v: _parse_named_or_int(v, LED_COLORS, "led-color"))
    p_lights.add_argument("--led-saturation", type=int, help="0-9")
    p_lights.add_argument("--led-rainbow", type=_parse_bool)
    p_lights.add_argument("--winlock", type=_parse_bool)
    p_lights.add_argument("--show", type=_parse_slot)
    p_lights.set_defaults(func=cmd_lights)

    p_preset = sub.add_parser("preset", help="List or apply lighting presets")
    p_preset.add_argument("name", nargs="?")
    p_preset.add_argument("--list", "-l", action="store_true")
    p_preset.add_argument("--file", help="Load presets from a JSON file")
    p_preset.set_defaults(func=cmd_preset)

    p_up = sub.add_parser("upload", help="Upload static images or animated GIFs (requires Pillow)")
    p_up.add_argument("--slot0", help="Image or GIF path for slot 0")
    p_up.add_argument("--slot1", help="Image or GIF path for slot 1")
    p_up.add_argument("--ms", type=int, help="Animation frame delay in ms (min 60, default 100)")
    p_up.add_argument("--show", type=_parse_slot)
    p_up.add_argument("--fit", choices=["cover", "contain", "stretch"], default="cover")
    p_up.add_argument("--max-frames", type=int, default=DEFAULT_MAX_FRAMES)
    p_up.set_defaults(func=cmd_upload)

    p_reset = sub.add_parser("reset", help="Reset keyboard configuration to factory defaults")
    p_reset.set_defaults(func=cmd_reset)

    p_web = sub.add_parser("web", help="Serve the web UI with local HID bridge (works in Firefox, Safari, Chrome, Edge)")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8765)
    p_web.add_argument("--open", action="store_true", help="Open in default browser")
    p_web.add_argument("--demo", action="store_true", help="Run bridge with an in-memory mock keyboard")
    p_web.add_argument("--max-frames", type=int, default=DEFAULT_MAX_FRAMES)
    p_web.set_defaults(func=cmd_web)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (GMKError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
