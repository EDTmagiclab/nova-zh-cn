"""Help the project's ctypes/libusb code find libusb-1.0 on Windows and macOS without modifying it.

gx80_usb_probe.LibUSB loads `ctypes.util.find_library("usb-1.0") or "libusb-1.0.so.0"`. On Linux the system
library is found. On Windows/macOS the app ships the library (taken from the `libusb-package` wheel)
inside the Python package; this shim makes find_library return that file when nothing else is found.
"""
from __future__ import annotations

import ctypes.util
import os
from pathlib import Path

_installed = False


def bundled_library() -> str | None:
    env = os.environ.get("GX80_LIBUSB")
    if env and Path(env).exists():
        return env
    # the app ships the library next to the engine: <engine>/libusb/libusb-1.0.{dll,dylib,so*}
    here = Path(__file__).resolve().parent.parent / "libusb"
    if here.is_dir():
        for pattern in ("libusb-1.0.dll", "libusb-1.0*.dylib", "libusb-1.0.so*"):
            found = sorted(here.glob(pattern))
            if found:
                return str(found[0])
    try:
        import libusb_package  # type: ignore
        p = libusb_package.get_library_path()
        return str(p) if p else None
    except Exception:
        return None


def install() -> None:
    global _installed
    if _installed:
        return
    original = ctypes.util.find_library

    def find_library(name):
        try:
            found = original(name)
        except Exception:      # e.g. Windows without PATH in the environment (seen under Wine)
            found = None
        if found is None and name in ("usb-1.0", "libusb-1.0"):
            found = bundled_library()
        return found

    ctypes.util.find_library = find_library
    _installed = True


def libusb_available() -> str | None:
    install()
    return ctypes.util.find_library("usb-1.0")
