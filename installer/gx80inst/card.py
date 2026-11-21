"""Prepare the SD card (in the computer's card reader) for each camera-side step, and verify the copy.

Card layouts reproduce the owner's flashes (GX80_MOD_STATUS.md): the package alone in the card root as
GX80_V12.bin (flashes 1 and 2: "altri file in hold/"), plus the test GX80LDR.BIN for the loader flash (flash 3).
Card helpers (DCIM check, case-insensitive names, fsync'd writes) are reused from dist/nova_card.py.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import os
import shutil
import sys
from pathlib import Path
from typing import Optional

from . import EXIT_START, EXIT_VERIFY, EXIT_WRITE, InstallerError, paths
from .package import package_path, sha_file, verify_package
from .targets import Targets

HOLD_DIR = "GX80HOLD"
LOADER_FILE = "GX80LDR.BIN"


def _nova_card():
    d = str(paths.DIST_DIR)
    if d not in sys.path:
        sys.path.insert(0, d)
    import nova_card  # release tool in tools/release/ (used unchanged)
    return nova_card


def test_payload(prof: dict) -> bytes:
    tp = prof["test_payload"]
    data = (paths.repo_root() / tp["path"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != tp["sha256"]:
        raise InstallerError(f"test payload {tp['path']} does not match its expected SHA-256", EXIT_VERIFY)
    return data


def plan_files(t: Targets, prof: dict, purpose: str) -> tuple[list, list]:
    """Returns (writes, None). writes = [(card name, description, bytes-or-path, sha256, package name or None)]."""
    writes = []
    if purpose.startswith("flash:") or purpose == "restore":
        name = prof["restore_package"] if purpose == "restore" else purpose.split(":", 1)[1]
        p = prof["packages"][name]
        writes.append((prof["card_name"], f"package '{name}'", package_path(prof, name), p["sha256"], name))
        if purpose != "restore" and p["result_state"] == "installed":
            writes.append((LOADER_FILE, "test payload (loader/payload_a.bin)", test_payload(prof),
                           prof["test_payload"]["sha256"], None))
    elif purpose != "final":
        raise InstallerError(f"unknown card purpose {purpose!r}")
    return writes, None


MIN_FREE_MARGIN = 16 * 1024 * 1024


def candidate_roots(system: Optional[str] = None, user: Optional[str] = None,
                    exists=os.path.isdir, listdir=os.listdir) -> list[Path]:
    """Where removable cards appear on each operating system (no device access: directory listings only)."""
    import platform
    system = system or platform.system()
    out: list = []
    if system == "Windows":
        from pathlib import PureWindowsPath
        return [PureWindowsPath(f"{c}:\\") for c in "DEFGHIJKLMNOPQRSTUVWXYZ" if exists(f"{c}:\\")]
    user = user or os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    bases = ["/Volumes"] if system == "Darwin" else [f"/media/{user}", f"/run/media/{user}", "/media", "/mnt"]
    for b in bases:
        if not exists(b):
            continue
        try:
            names = sorted(listdir(b))
        except OSError:
            continue
        for n in names:
            p = os.path.join(b, n)
            if exists(p) and Path(p) not in out and not (system == "Darwin" and n == "Macintosh HD"):
                out.append(Path(p))
    return out


def has_dcim(card) -> bool:
    try:
        return any(e.name.upper() == "DCIM" and e.is_dir() for e in os.scandir(card))
    except OSError:
        return False


def find_cards(system: Optional[str] = None, roots=None) -> list[Path]:
    """Mounted folders that look like a camera card (a DCIM folder in the top level)."""
    roots = candidate_roots(system) if roots is None else roots
    return [Path(r) for r in roots if has_dcim(r)]


def check_ready(card: Path, need: int) -> list[str]:
    """Plain-language problems that stop the card step, each with its fix. Empty list = ready."""
    card = Path(card)
    if not card.is_dir():
        return [f"The card folder {card} was not found. Put the card in the card reader and try again."]
    if not has_dcim(card):
        return ["This card has not been prepared by the camera. Fix: put it in the camera, format it there "
                "(MENU > Setup > Format), take one photo, then put it back in the computer."]
    probs = []
    probe = card / ".gx80-write-test"
    try:
        with open(probe, "wb") as f:
            f.write(b"x")
        probe.unlink()
    except OSError:
        probs.append("The card cannot be written (it is locked or read-only). Fix: take it out, slide the small "
                     "switch on its side away from LOCK, and put it back.")
    free = shutil.disk_usage(card).free
    if free < need + MIN_FREE_MARGIN:
        probs.append(f"The card does not have enough free space: {free // 1048576} MB free, "
                     f"{(need + MIN_FREE_MARGIN) // 1048576} MB needed. Fix: use a card of at least 1 GB, formatted "
                     "in the camera (formatting erases it: copy your photos first).")
    return probs


def root_files(card: Path) -> list[Path]:
    out = []
    for e in sorted(os.scandir(card), key=lambda e: e.name.upper()):
        if e.is_file() and not e.name.startswith("."):
            out.append(Path(e.path))
    return out


def stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def prepare(t: Targets, prof: dict, card: Path, purpose: str, ui, dry_run: bool = False, force: bool = False,
            nova_zip: Optional[Path] = None, confirm: bool = True) -> int:
    nc = _nova_card()
    card = Path(card)
    writes, _ = plan_files(t, prof, purpose)
    need0 = sum((src.stat().st_size if isinstance(src, Path) else len(src)) for _, _, src, _, _ in writes)
    probs = check_ready(card, need0) if not dry_run else ([] if has_dcim(card) or force else
                                                           check_ready(card, need0)[:1])
    if force and probs and probs[0].startswith("This card has not"):
        probs = probs[1:]
    if probs:
        raise InstallerError("\n".join(probs), EXIT_START)
    for _, what, src, _, pkg in writes:
        if pkg:
            ui.say(f"Checking {what}: {src.name} ...")
            verify_package(t, prof, pkg)

    # what to move out of the card root into GX80HOLD/<stamp>/
    tp_sha = prof["test_payload"]["sha256"]
    holds = []
    for f in root_files(card):
        up = f.name.upper()
        if purpose == "final":
            if up == prof["card_name"].upper():
                holds.append(f)
            elif up == LOADER_FILE and sha_file(f) == tp_sha:
                holds.append(f)
        else:
            holds.append(f)     # the owner flashed with nothing else in the card root

    need = sum((src.stat().st_size if isinstance(src, Path) else len(src)) for _, _, src, _, _ in writes)
    free = shutil.disk_usage(card).free
    ui.title(f"SD card: {card}  ({purpose})")
    for f in holds:
        ui.say(f"  move   {f.name}  ->  {HOLD_DIR}/<date-time>/{f.name}")
    for name, what, src, digest, _ in writes:
        ui.say(f"  write  {name}  ({what}, SHA-256 {digest[:16]}...)")
    if purpose == "final" and nova_zip:
        ui.say(f"  then   install NOVA release {nova_zip.name} with nova_card.py")
    if not holds and not writes and not nova_zip:
        ui.say("  nothing to do")
    if free < need + MIN_FREE_MARGIN:
        raise InstallerError(f"The card does not have enough free space ({free // 1048576} MB free, "
                             f"{(need + MIN_FREE_MARGIN) // 1048576} MB needed).", EXIT_START)
    if dry_run:
        ui.say("[dry-run] the card was not changed.")
        return 0
    if confirm:
        ui.require_yes("Change the card as listed above?")

    try:
        if holds:
            hold = nc.unique_dir(card / HOLD_DIR, stamp())
            hold.mkdir(parents=True)
            for f in holds:
                before = sha_file(f)
                dst = hold / f.name
                shutil.move(str(f), str(dst))
                if sha_file(dst) != before:
                    raise InstallerError(f"moving {f.name} to {hold} changed it", EXIT_WRITE)
            ui.say(f"Moved {len(holds)} file(s) to {hold}")
        for name, what, src, digest, _ in writes:
            data = src.read_bytes() if isinstance(src, Path) else src
            dst = nc.target_path(card, name)
            ui.say(f"Copying {what} to {dst} ...")
            nc.write_file(dst, data)
            got = sha_file(dst)
            if got != digest:
                raise InstallerError(f"{name} on the card does not match after copying (got {got[:16]}...). "
                                     "The card may be faulty: try another card.", EXIT_WRITE)
            ui.say(f"  read back and verified {name}")
    except OSError as e:
        raise InstallerError(f"writing to the card failed: {e}. Fix the problem (card full? write-protect "
                             "switch?) and run this step again.", EXIT_WRITE) from None

    if purpose == "final" and nova_zip:
        nova_release_matches(prof, nova_zip)
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = nc.main(["install", str(nova_zip), str(card)] + (["--force"] if force else []))
        for line in buf.getvalue().splitlines():
            ui.raw("    | " + line)
        if rc != 0:
            raise InstallerError(f"nova_card.py install failed (exit {rc})", EXIT_WRITE if rc == 3 else EXIT_VERIFY)
    ui.say("Card ready. Eject it safely before removing it from the computer.")
    return 0


def nova_release_matches(prof: dict, nova_zip: Path) -> None:
    """A NOVA build only works on the firmware version it was built for. Releases made by the current
    make_release.py carry no firmware field and are v1.2 builds; a release for 1.3 must say "firmware": "1.3"."""
    import json
    import zipfile
    try:
        with zipfile.ZipFile(nova_zip) as z:
            m = json.loads(z.read("NOVA-MANIFEST.json").decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise InstallerError(f"{nova_zip} is not a NOVA release ({e}).", EXIT_START) from None
    fw = str(m.get("firmware", "1.2"))
    if fw != prof["label"]:
        raise InstallerError(f"This NOVA release ({m.get('version', '?')}) is built for camera firmware {fw}, but "
                             f"the camera has firmware {prof['label']}. Fix: download the NOVA release for firmware "
                             f"{prof['label']}. The card was left without NOVA.", EXIT_START)


def check_card(t: Targets, prof: dict, card: Path, purpose: str, ui) -> int:
    """Re-verify the card (e.g. after ejecting and re-inserting it, so the data comes from the card, not a cache)."""
    nc = _nova_card()
    writes, _ = plan_files(t, prof, purpose)
    bad = []
    for name, what, _, digest, _ in writes:
        p = nc.card_path_of(Path(card), name)
        if p is None:
            bad.append(f"{name} missing")
        elif sha_file(p) != digest:
            bad.append(f"{name} differs")
        else:
            ui.say(f"  OK  {name} ({what})")
    others = [f.name for f in root_files(Path(card)) if f.name.upper() not in {w[0].upper() for w in writes}]
    if others and purpose != "final":
        ui.warn("other files in the card root: " + ", ".join(others) + " (the owner flashed with none)")
    if bad:
        raise InstallerError("card check failed: " + "; ".join(bad), EXIT_VERIFY)
    return 0
