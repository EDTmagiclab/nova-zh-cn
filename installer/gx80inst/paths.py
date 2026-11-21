"""Where things are. In the NOVA repository the installer lives in <repo>/installer and the release helpers
(nova_card.py) in <repo>/tools/release. The firmware workspace (official packages, signed packages, the project scripts
the installer wraps) is not part of the repository: point GX80_REPO at it (see docs/installation-first-time.md)."""
from __future__ import annotations

import os
from pathlib import Path

INSTALLER_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = INSTALLER_DIR.parent
DIST_DIR = REPO_DIR / "tools" / "release"   # nova_card.py, make_release.py


def repo_root() -> Path:
    env = os.environ.get("GX80_REPO")
    return Path(env).resolve() if env else REPO_DIR


def targets_file() -> Path:
    env = os.environ.get("GX80_TARGETS")
    return Path(env) if env else INSTALLER_DIR / "data" / "targets.json"


def work_dir() -> Path:
    """Large temporary files (rebuild self-test). Never /tmp: <repo>/tmp/dist_work by default."""
    env = os.environ.get("GX80_WORKDIR")
    return Path(env) if env else repo_root() / "tmp" / "dist_work"


def log_dir() -> Path:
    env = os.environ.get("GX80_LOGDIR")
    return Path(env) if env else INSTALLER_DIR / "logs"


def backup_dir() -> Path:
    env = os.environ.get("GX80_BACKUPDIR")
    return Path(env) if env else INSTALLER_DIR / "backups"


# Existing project scripts that the installer wraps (never modified by the installer).
SCRIPTS = {
    "probe": "gx80_usb_probe.py",        # LibUSB transport, 0x5c block read, 0x38 word read
    "ramread": "gx80_ram_patch.py",      # read(usb, linked_addr, n)
    "pubkey": "gx80_pubkey_patch.py",    # --inspect / --apply / --restore (RAM only)
    "backup": "gx80_backup_area.py",     # read-only area backup (opcode 0x38)
    "rebuild": "gx80_rebuild.py",        # offline package rebuild (decrypt, patch, re-encrypt, CRC)
    "sign": "gx80_sign.py",              # offline signing / verification with the project key
}


def script(name: str) -> Path:
    return repo_root() / SCRIPTS[name]
