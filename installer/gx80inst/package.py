"""The firmware package: locate the file the owner's camera runs, verify it, and (maintainer, Linux) rebuild it
offline with the existing gx80_rebuild.py + gx80_sign.py and confirm the rebuild is bit-identical."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib
from pathlib import Path
from typing import Optional

from . import EXIT_START, EXIT_VERIFY, InstallerError, paths
from .targets import Targets, h

UPD_MAGIC = b"UPD\0"
MODEL_CODE = b"MC262"     # package model field at file offset 0x0c (GX80 internal model code, research doc 01)


def sha_file(p: Path) -> str:
    d = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            d.update(chunk)
    return d.hexdigest()


def _sign_module():
    root = str(paths.repo_root())
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        import gx80_sign  # existing project script: P-256 sign / verify, pure Python
    except ImportError as e:
        raise InstallerError(f"cannot load gx80_sign.py from {root}: {e}") from None
    return gx80_sign


def package_path(prof: dict, name: str) -> Path:
    try:
        rel = prof["packages"][name]["file"]
    except KeyError:
        raise InstallerError(f"no package {name!r} for firmware {prof['id']}") from None
    return paths.repo_root() / rel


def verify_package(t: Targets, prof: dict, name: str, data: Optional[bytes] = None) -> dict:
    """Full offline check of one package file. Returns facts; raises InstallerError(EXIT_VERIFY) on mismatch."""
    p = prof["packages"][name]
    path = package_path(prof, name)
    if data is None:
        if not path.is_file():
            raise InstallerError(f"package file not found: {path}", EXIT_START)
        data = path.read_bytes()
    problems = []
    if len(data) != p["size"]:
        problems.append(f"size {len(data)} != {p['size']}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != p["sha256"]:
        problems.append(f"SHA-256 {digest} != expected {p['sha256']}")
    if data[:4] != UPD_MAGIC or data[0x0c:0x0c + len(MODEL_CODE)] != MODEL_CODE:
        problems.append("not a GX80 (MC262) update package")
    crc = zlib.crc32(data[0x200:]) & 0xFFFFFFFF
    if struct.unpack_from("<I", data, 0x40)[0] != crc:
        problems.append("outer CRC32 does not match")
    sig_ok = False
    if not problems:
        gs = _sign_module()
        sig_ok = gs.verify(bytes.fromhex(t.public_key_le), gs.extent(data), bytes(data[0x220:0x260]))
        if not sig_ok:
            problems.append("signature does not verify with the project public key")
    if problems:
        raise InstallerError(f"package {path.name} failed verification: " + "; ".join(problems), EXIT_VERIFY)
    return {"path": str(path), "sha256": digest, "size": len(data), "signature": "valid (project key)",
            "header_version": f"0x{struct.unpack_from('<H', data, 0x1c)[0]:04x}"}


# ---------------------------------------------------------------------------- key guard

def project_key_path(t: Targets) -> Path:
    return paths.repo_root() / t.key_path


def check_project_key(t: Targets) -> Path:
    """gx80_sign.keyfile() silently CREATES a new random key when the file is missing. Never let that happen:
    the key file must exist and its public key must be the one in the owner's camera."""
    kp = project_key_path(t)
    if not kp.is_file():
        raise InstallerError(f"project key not found at {kp}. It is required for the RAM key step and for the "
                             "rebuild self-test. (The installer never creates a key.)", EXIT_START)
    gs = _sign_module()
    try:
        d = int(json.loads(kp.read_text())["d"], 16)
    except (ValueError, KeyError) as e:
        raise InstallerError(f"project key file {kp} is unreadable: {e}", EXIT_START) from None
    pub = gs.pub_le(d).hex()
    if pub != t.public_key_le:
        raise InstallerError(f"the key in {kp} is not the project key installed on the owner's camera "
                             f"(public key {pub[:16]}... != {t.public_key_le[:16]}...)", EXIT_VERIFY)
    return kp


# ---------------------------------------------------------------------------- rebuild self-test

def official_candidates(prof: dict, explicit: Optional[str] = None) -> list[Path]:
    o = prof["official_package"]
    cands = [explicit] if explicit else []
    env = os.environ.get("GX80_OFFICIAL_" + prof["id"].replace("v", "V").replace(".", ""))
    if env:
        cands.append(env)
    for s in o["search"]:
        s = os.path.expanduser(s)
        cands.append(s if os.path.isabs(s) else str(paths.repo_root() / s))
    return [Path(c) for c in cands if c]


def find_official(prof: dict, explicit: Optional[str] = None) -> Path:
    """The official Panasonic package (only needed to build or self-test project packages). Accepts the .bin or
    Panasonic's .zip that contains it (the .zip is unpacked into the work folder)."""
    o = prof["official_package"]
    cands = official_candidates(prof, explicit)
    for p in cands:
        if not p.is_file():
            continue
        if p.suffix.lower() == ".zip":
            import zipfile
            try:
                with zipfile.ZipFile(p) as z:
                    member = next((n for n in z.namelist() if n.upper().endswith(o["name"].upper())), None)
                    if member is None:
                        continue
                    dst = paths.work_dir() / "official" / o["name"]
                    if not (dst.is_file() and sha_file(dst) == o["sha256"]):
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(member) as src, open(dst, "wb") as f:
                            for chunk in iter(lambda: src.read(1 << 20), b""):
                                f.write(chunk)
                    p = dst
            except zipfile.BadZipFile:
                continue
        if p.stat().st_size == o["size"] and sha_file(p) == o["sha256"]:
            return p
        raise InstallerError(f"{p} is not Panasonic's official {o['name']} (size or SHA-256 differs; expected "
                             f"{o['size']} bytes, SHA-256 {o['sha256']}).", EXIT_VERIFY)
    raise InstallerError(official_missing_text(prof), EXIT_START)


def official_missing_text(prof: dict) -> str:
    o = prof["official_package"]
    return (f"The official Panasonic firmware file {o['name']} (version {prof['label']}) is needed for this step "
            f"but was not found.\n  Download '{o['download']}' from Panasonic's support site "
            f"({o['download_site']}), unpack it if needed, and put {o['name']} into the folder "
            f"{paths.repo_root() / 'firmware'}.\n  The file must be exactly {o['size']} bytes with SHA-256 "
            f"{o['sha256']}.")


def rebuild_prerequisites() -> list[str]:
    """What gx80_rebuild.py needs (hard-coded in that script): the AES-5 codec binary and the reference
    project's record parser. Returns a list of missing items (empty = ready)."""
    missing = []
    root = paths.repo_root()
    if not sys.platform.startswith("linux"):
        missing.append("a Linux computer (the AES-5 codec panasonic_aes5 is a Linux program)")
    if not paths.script("rebuild").is_file():
        missing.append(str(paths.script("rebuild")))
    if not (root / "panasonic_aes5").is_file():
        missing.append(str(root / "panasonic_aes5") + " (AES-5 codec, Linux binary)")
    if reference_tools() is None:
        missing.append("tz30_control_verify.py (reference project's package parser, imported by gx80_rebuild.py); "
                       "expected in " + " or ".join(str(p) for p in REFERENCE_TOOLS))
    return missing


REFERENCE_TOOLS = [Path("ext/opencode_tmp/lumix-firmware-research/tools"),
                   Path("/tmp/opencode/lumix-firmware-research/tools")]


def reference_tools() -> Optional[Path]:
    for p in REFERENCE_TOOLS:
        q = p if p.is_absolute() else paths.repo_root() / p
        if (q / "tz30_control_verify.py").is_file():
            return q
    return None


def recipe_patches(t: Targets, prof: dict, name: str) -> list[str]:
    """--patch arguments for gx80_rebuild.py, derived from the project's own sources (loader JSON, key file)."""
    out = []
    for step in prof["packages"][name]["recipe"]:
        if step["kind"] == "pubkey":
            out.append(f"{step['component']}:{step['offset']}:{t.public_key_le}")
        elif step["kind"] == "loader_json":
            j = json.loads((paths.repo_root() / step["path"]).read_text())
            base = h(step["link_base"])
            out.append(f"{step['component']}:{hex(j['blob_addr'] - base)}:{j['blob']}")
            for hk in j["hooks"]:
                addr = h(hk["addr"]) if isinstance(hk["addr"], str) else hk["addr"]
                out.append(f"{step['component']}:{hex(addr - base)}:{hk['new']}")
        else:
            raise InstallerError(f"unknown recipe step {step['kind']!r}")
    return out


def bump_header(prof: dict, data: bytearray) -> None:
    """Header version 1.20 -> 1.21 (two bytes; found by comparing the official file with the flashed packages).
    The camera's reported version is unaffected (it comes from program, research doc 03)."""
    for b in prof["header_bump"]:
        off, old, new = h(b["offset"]), h(b["old"]), h(b["new"])
        if data[off] != old:
            raise InstallerError(f"header byte at 0x{off:x} is 0x{data[off]:02x}, expected 0x{old:02x}", EXIT_VERIFY)
        data[off] = new


def _env() -> dict:
    return {"TMPDIR": str(paths.work_dir()),    # gx80_rebuild.py uses tempfile: keep its files out of /tmp
            "GX80_EXTRA_PATH": str(reference_tools() or "")}


def build_package(t: Targets, prof: dict, name: str, out: Path, runner, ui, official: Optional[str] = None,
                  keep: bool = False) -> Optional[str]:
    """Build one project package from the official file with the existing gx80_rebuild.py + gx80_sign.py:
    patches from the recipe, header version +1 (two bytes), signature with the project key. Returns its SHA-256
    (None in dry-run)."""
    missing = rebuild_prerequisites()
    if missing:
        raise InstallerError("building a firmware package needs (maintainer tool, Linux):\n  " + "\n  ".join(missing),
                             EXIT_START)
    kp = check_project_key(t)
    off = find_official(prof, official)
    wd = paths.work_dir() / "rebuild"
    wd.mkdir(parents=True, exist_ok=True)
    u, v = wd / f"{prof['id']}-{name}.unsigned.bin", wd / f"{prof['id']}-{name}.bumped.bin"
    ui.say(f"Building '{name}' for firmware {prof['label']} from {off.name} ...")
    args = [str(off), str(u)]
    for pa in recipe_patches(t, prof, name):
        args += ["--patch", pa]
    if runner.run("rebuild", args, _env()) != 0:
        raise InstallerError(f"gx80_rebuild.py failed for {name}", EXIT_VERIFY)
    if runner.dry_run:
        ui.say("  [dry-run] would raise the header version by one and sign with the project key")
        return None
    data = bytearray(u.read_bytes())
    bump_header(prof, data)
    v.write_bytes(data)
    out.parent.mkdir(parents=True, exist_ok=True)
    if runner.run("sign", [str(v), str(out), "--key", str(kp)], _env()) != 0:
        raise InstallerError(f"gx80_sign.py failed for {name}", EXIT_VERIFY)
    if not keep:
        for q in (u, v):
            q.unlink(missing_ok=True)
    return sha_file(out)


def rebuild_selftest(t: Targets, prof: dict, names: list[str], runner, ui, official: Optional[str] = None,
                     keep: bool = False) -> bool:
    """Rebuild each package into the work folder and compare with the expected SHA-256 (bit-identical)."""
    ok = True
    for name in names:
        exp = prof["packages"][name]["sha256"]
        s = paths.work_dir() / "rebuild" / f"{prof['id']}-{name}.signed.bin"
        got = build_package(t, prof, name, s, runner, ui, official, keep)
        if got is None:
            continue
        same = got == exp
        ok &= same
        ui.say(f"  {name}: rebuilt SHA-256 {got} -> "
               + (f"BIT-IDENTICAL to {prof['packages'][name]['file']}" if same else f"DIFFERENT from {exp}"))
        if not keep:
            s.unlink(missing_ok=True)
    return ok
