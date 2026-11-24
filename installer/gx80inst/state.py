"""Single-instance lock and saved progress, so that a closed window, a pulled cable or a second double-click never
leaves the user guessing. The camera itself is always re-read before anything is done: the saved progress is only
used to explain where the last run stopped."""
from __future__ import annotations

import datetime as _dt
import json
import os
import socket
from pathlib import Path
from typing import Optional

from . import EXIT_START, InstallerError, paths


def state_dir() -> Path:
    env = os.environ.get("GX80_STATEDIR")
    if env:
        return Path(env)
    d = paths.data_dir()
    return d / "state" if d else paths.INSTALLER_DIR / "state"


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259                                     # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Lock:
    """Lock file with pid + host. A lock left by a closed window (dead pid) is taken over."""

    def __init__(self, name: str = "installer.lock"):
        self.path = state_dir() / name
        self.held = False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    info = json.loads(self.path.read_text())
                except (OSError, ValueError):
                    info = {}
                if info.get("host") == socket.gethostname() and not _alive(int(info.get("pid", 0))):
                    self.path.unlink(missing_ok=True)      # stale: the window was closed
                    continue
                raise InstallerError("The installer is already running in another window. Use that window, or "
                                     "close it first.", EXIT_START) from None
            with os.fdopen(fd, "w") as f:
                json.dump({"pid": os.getpid(), "host": socket.gethostname(),
                           "since": _dt.datetime.now().isoformat(timespec="seconds")}, f)
            self.held = True
            return
        raise InstallerError("Could not create the lock file " + str(self.path), EXIT_START)

    def release(self) -> None:
        if self.held:
            self.path.unlink(missing_ok=True)
            self.held = False

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *a):
        self.release()


class Progress:
    """progress.json: last step reached, per camera serial."""

    def __init__(self):
        self.path = state_dir() / "progress.json"

    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def last(self, serial: Optional[str] = None) -> Optional[dict]:
        d = self.load()
        if serial and serial in d:
            return d[serial]
        return d.get("_last")

    def save(self, serial: str, step: str, detail: str = "", done: bool = False) -> None:
        d = self.load()
        rec = {"step": step, "detail": detail, "done": done,
               "time": _dt.datetime.now().isoformat(timespec="seconds")}
        d[serial or "camera"] = rec
        d["_last"] = dict(rec, serial=serial)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
