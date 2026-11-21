"""The guided installation. Everything is detected automatically; the user only does physical things (cable,
battery, card, buttons) and confirms each irreversible step once. Read-only checks before and after every step.
--dry-run walks the same steps against a simulated camera and changes nothing anywhere."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Optional

from . import (EXIT_ABORTED, EXIT_OK, EXIT_REFUSED, EXIT_START, EXIT_VERIFY, EXIT_WRITE, InstallerError, paths)
from . import card as cardmod
from .package import check_project_key, package_path, verify_package
from .state import Progress
from .targets import CameraFacts, Decision, Targets, decide, parse_identity

DISCLAIMER = [
    "Unofficial community project. No warranty. Not made or supported by Panasonic.",
    "The camera's firmware will be replaced. If the camera loses power while it writes",
    "its firmware, it may never start again, and no repair method is known.",
]

CONNECT = ("Connect the camera to this computer with its USB cable (straight into the computer, not a hub). "
           "Turn the mode dial to P. Switch the camera on.")
SERVICE_START = ("The camera was not found. Switch the camera OFF. Then hold down these three buttons together: "
                 "PLAYBACK, AF/AE LOCK and the RIGHT arrow, and switch the camera ON while holding them. "
                 "Let go when the screen comes on.")

STATE_TEXT = {"stock": "Panasonic firmware, nothing installed yet",
              "keyed": "first update done, second update still to do",
              "installed": "project firmware installed",
              "unknown": "changed in a way the installer does not know"}


def describe(ui, d: Decision, facts: Optional[CameraFacts]) -> None:
    ui.title("Camera check (nothing is changed)")
    for n in d.notes:
        ui.say("  " + n)
    if d.state != "n/a":
        ui.say(f"  firmware: {STATE_TEXT[d.state]}")
    if d.loader_ok is not None:
        ui.say("  SD loader test: " + ("passed" if d.loader_ok else "FAILED"))
    if d.unrestricted is not None:
        ui.say("  regional video restrictions: " + ("none (like the developer's camera)" if d.unrestricted
                                                    else "active (optional removal: REGION-UNLOCK.md)"))
    for r in d.reasons:
        ui.say("  PROBLEM: " + r)
    ui.say("Result: " + ("OK" if d.supported else "this camera cannot be used"))


class Flow:
    def __init__(self, t: Targets, ui, cam, runner, dry_run: bool = False, route: Optional[str] = None,
                 card: Optional[str] = None, nova_zip: Optional[str] = None, skip_backup: bool = False,
                 card_finder: Optional[Callable] = None, ram_key_fn: Optional[Callable] = None):
        self.t, self.ui, self.cam, self.runner = t, ui, cam, runner
        self.dry_run = dry_run
        self.route_name = route
        self.card = Path(card) if card else None
        self.nova_zip = Path(nova_zip) if nova_zip else None
        self.skip_backup = skip_backup
        self.card_finder = card_finder or cardmod.find_cards
        self.ram_key_fn = ram_key_fn
        self.last_facts: Optional[CameraFacts] = None
        self.progress = Progress() if not dry_run else None
        self.serial = "camera"
        self.step_no = 0
        self.steps_total = 0
        self.result_line = ""
        self.pending_key_problem = None

    # ------------------------------------------------------------ prompt helpers (automatic in dry-run)
    def _pause(self, msg: str) -> str:
        if self.dry_run:
            self.ui.say(f"  [dry-run] would wait: {msg}")
            return ""
        return self.ui.ask_text(msg + " Then press Enter.")

    def _confirm(self, word: str, what: str, if_fails: str) -> None:
        """The one confirmation of an irreversible step: what happens, what to do if it fails, type a word."""
        self.ui.say(f"If it fails: {if_fails}")
        if self.dry_run:
            self.ui.say(f"  [dry-run] would ask you to type {word} to {what}")
            return
        self.ui.require_word(word, what)

    def _yes(self, prompt: str, default: bool = True) -> bool:
        if self.dry_run:
            self.ui.say(f"  [dry-run] would ask: {prompt} (assuming {'yes' if default else 'no'})")
            return default
        return self.ui.ask_yes(prompt, default)

    def _step(self, title: str) -> None:
        self.step_no += 1
        n = f" of {self.steps_total}" if self.steps_total else ""
        self.ui.title(f"Step {self.step_no}{n}: {title}")
        self._save(title)

    def _save(self, step: str, done: bool = False) -> None:
        if self.progress is not None:
            try:
                self.progress.save(self.serial, step, done=done)
            except OSError:
                pass

    # ------------------------------------------------------------ check
    def check(self, quiet: bool = False) -> Decision:
        facts = self.cam.facts()
        self.last_facts = facts
        if facts.usb_strings.get("serial"):
            self.serial = "".join(c for c in facts.usb_strings["serial"] if c.isalnum()) or "camera"
        d = decide(self.t, facts)
        self.ui.log("facts: " + json.dumps({k: (v.hex() if isinstance(v, bytes) else v)
                                            for k, v in facts.__dict__.items()}, default=str))
        if not quiet:
            describe(self.ui, d, facts)
        return d

    def _connect_and_check(self, why: str, first: bool = False) -> Decision:
        self.ui.say(CONNECT if first else "Connect the camera with the USB cable and switch it on.")
        self._pause("When the camera is on,")
        tries = 0
        while True:
            try:
                return self.check()
            except InstallerError as e:
                if e.code != EXIT_START:
                    raise
                tries += 1
                self.ui.say(str(e).split("\n  (detail")[0])
                if tries == 1 and "not found" in str(e):
                    self.ui.say(SERVICE_START)
                if self.dry_run or tries > 5 or not self.ui.ask_yes("Try again now?", True):
                    raise

    # ------------------------------------------------------------ install
    def route(self, prof: dict) -> list[str]:
        name = self.route_name or prof["default_route"]
        if name not in prof["routes"]:
            raise InstallerError(f"unknown route {name!r}; choose one of {', '.join(prof['routes'])}")
        if name != prof["default_route"]:
            self.ui.warn(f"route '{name}': {prof['routes'][name]['note']}")
        return list(prof["routes"][name]["packages"])

    @staticmethod
    def remaining(prof: dict, route: list[str], state: str) -> list[str]:
        if state == "stock":
            return route
        if state == "keyed":
            keyed_idx = [i for i, p in enumerate(route) if prof["packages"][p]["result_state"] == "keyed"]
            return route[keyed_idx[-1] + 1:] if keyed_idx else [p for p in route
                                                                 if prof["packages"][p]["result_state"] == "installed"]
        return []

    def preflight(self, prof: dict, route: list[str]) -> None:
        """Offline: the project packages for this firmware, the test file, the key and the RAM-key tool."""
        for name in route:
            if not package_path(prof, name).is_file():
                self.build_missing(prof, name)
            verify_package(self.t, prof, name)
        cardmod.test_payload(prof)
        problems = []
        try:
            check_project_key(self.t)
        except InstallerError as e:
            problems.append(str(e))
        if problems:
            self.pending_key_problem = "\n".join(problems)

    def build_missing(self, prof: dict, name: str) -> None:
        """A project package file is missing: build it from Panasonic's official file if this computer can
        (Linux with the project's tools); otherwise say exactly what is missing."""
        from .package import build_package, rebuild_prerequisites
        out = package_path(prof, name)
        missing = rebuild_prerequisites()
        if missing:
            raise InstallerError(f"The project firmware file {out.name} for firmware {prof['label']} is missing from "
                                 "this installer folder. Fix: download the complete installer again (it contains "
                                 "this file).", EXIT_START)
        self.ui.say(f"The project firmware file {out.name} is not here yet; building it from Panasonic's official "
                    f"firmware {prof['label']} (a few minutes) ...")
        got = build_package(self.t, prof, name, out, self.runner, self.ui)
        if got and got != prof["packages"][name]["sha256"]:
            out.unlink()
            raise InstallerError(f"The rebuilt {out.name} does not match the expected file; it was deleted.",
                                 EXIT_VERIFY)

    def install(self) -> int:
        self.ui.box(DISCLAIMER)
        if not self.dry_run:
            self.ui.require_yes("Do you want to continue?")
        last = self.progress.last() if self.progress else None
        if last and not last.get("done"):
            self.ui.say(f"Last time the installer stopped at: \"{last['step']}\" ({last['time']}). It will now look "
                        "at the camera and continue from where the camera really is.")

        self.steps_total = 0
        self._step("connect and check the camera")
        d = self._connect_and_check("first check", first=True)
        if not d.supported:
            self.result_line = "NOT DONE: this camera cannot be used (see PROBLEM above). Nothing was changed."
            return d.exit_code
        prof = d.profile
        if d.state == "installed":
            self.ui.say("The project firmware is already installed on this camera. Nothing will be written again.")
            return self.verify(already=d)
        route = self.route(prof)
        self.preflight(prof, route)
        todo = self.remaining(prof, route, d.state)
        # steps: check, backup, 2 per flash (card + update), final check, card clean-up, region note
        self.steps_total = 1 + 1 + 2 * len(todo) + 3
        self.ui.say(f"Firmware {prof['label']} detected: the installer uses the project firmware for {prof['label']}. "
                    f"{len(todo)} firmware update(s) to do.")
        if not d.area_tested:
            self.ui.say(f"Note: region {d.area_name} has not been tested with this installer yet; the developer's "
                        "camera is region EG. The checks after each step will tell if anything is different.")

        self._step("save a copy of the camera's calibration (nothing is changed)")
        self.backup()
        state = d.state
        for i, name in enumerate(todo, 1):
            state = self.flash(prof, name, state, i, len(todo))

        self._step("final check after a cold start (nothing is changed)")
        self.ui.say("Switch the camera off. Take the battery out, wait 10 seconds, put it back. Leave the card in. "
                    "Switch the camera on.")
        d = self._connect_and_check("cold-start check")
        if not (d.supported and d.state == "installed" and d.loader_ok):
            self.ui.say("STOP: after the cold start the camera is not as expected (see above). Keep the log; do "
                        "not try to update the camera again.")
            return self._stop(EXIT_VERIFY, "the final check failed")

        self._step("clean up the card")
        self.final_card(prof)
        restricted = d.unrestricted is False
        self.region_step(restricted)
        self._save("installation complete", done=True)
        self.result_line = (f"DONE: the project firmware for {prof['label']} is installed. Next: "
                            + ("remove the region/video restrictions (REGION-UNLOCK.md), then " if restricted else "")
                            + "put the NOVA files on the card (guide, 'After installing').")
        return EXIT_OK

    def region_step(self, restricted: bool) -> None:
        """Manual, optional, never automated: the owner's service-menu procedure (dist/REGION-UNLOCK.md)."""
        self._step("region / video restrictions (manual, optional)")
        if restricted:
            self.ui.say("Your camera still applies its regional video restrictions (the developer's camera does "
                        "not). To remove them, follow the service-menu procedure in REGION-UNLOCK.md (written by "
                        "the project owner). The camera and NOVA work without it, with the regional restrictions.")
        else:
            self.ui.say("Your camera has no regional video restrictions (like the developer's camera). Nothing to do.")

    def backup(self) -> None:
        bdir = paths.backup_dir() / self.serial
        out = bdir / "eep_area20.bin"
        if self.skip_backup:
            self.ui.warn("calibration backup skipped (--skip-backup)")
            return
        if out.with_suffix(".bin.json").is_file():
            self.ui.say("A copy of this camera's calibration already exists.")
            return
        self.ui.say("This reads (does not change) the camera's factory calibration and saves it on this computer. "
                    "It takes a few minutes. Keep the file private.")
        if not self.dry_run:
            bdir.mkdir(parents=True, exist_ok=True)
        rc = self.runner.run("backup", ["0x20", "0", "24576", str(out), "--resume"])
        if rc != 0:
            raise InstallerError("The copy of the calibration could not be finished. Nothing was changed on the "
                                 "camera. Run the installer again: it continues where it stopped.", EXIT_VERIFY)
        if not self.dry_run:
            data = out.read_bytes()
            man, model = parse_identity(data[0xBD40:0xBD70])
            if len(data) != 49152 or man != "Panasonic":
                raise InstallerError(f"The calibration copy looks wrong ({len(data)} bytes, {man} {model}).",
                                     EXIT_VERIFY)
            self.ui.say(f"Saved: {out}")

    def _find_card(self) -> Path:
        if self.card is not None:
            return self.card
        if self.dry_run:
            return None
        self.ui.say("Switch the camera off. Take the SD card out of the camera and put it in this computer's card "
                    "reader.")
        for _ in range(10):
            self._pause("When the card is in the computer,")
            cards = self.card_finder()
            if len(cards) == 1:
                self.ui.say(f"Card found: {cards[0]}")
                return cards[0]
            if len(cards) > 1:
                for i, c in enumerate(cards, 1):
                    self.ui.say(f"  {i}. {c}")
                ans = self.ui.ask_text("Several cards found. Type the number of the camera's card:")
                if ans.isdigit() and 1 <= int(ans) <= len(cards):
                    return cards[int(ans) - 1]
                continue
            self.ui.say("No camera card found. Make sure the card is fully in the reader. If the card is new, "
                        "format it in the camera first (MENU > Setup > Format) and take one photo.")
        return self._stop(EXIT_START, "no camera card was found")

    def prepare_card(self, prof: dict, purpose: str) -> None:
        card = self._find_card()
        if card is None:
            writes, _ = cardmod.plan_files(self.t, prof, purpose)
            if purpose == "final":
                self.ui.say("  [dry-run] final card: GX80_V12.bin and the test GX80LDR.BIN moved to GX80HOLD/"
                            + (f", then NOVA release {self.nova_zip.name} installed" if self.nova_zip else ""))
            else:
                self.ui.say(f"  [dry-run] card layout for {purpose}: " + ", ".join(w[0] for w in writes)
                            + " in the card root; every other file in the card root moved to GX80HOLD/")
            return
        cardmod.prepare(self.t, prof, card, purpose, self.ui, dry_run=self.dry_run,
                        nova_zip=self.nova_zip if purpose == "final" else None, confirm=False)
        if not self.dry_run:
            self.ui.say("Eject the card safely (computer: 'Eject' / 'Safely remove'), then put it back in the camera.")

    def _ram_key(self, prof: dict) -> int:
        if self.ram_key_fn is not None:
            return self.ram_key_fn(prof)
        tool = prof["ram_key"]["tool"]
        root = paths.repo_root()
        script_ok = (root / "decrypted_v12" / "program.plaintext.bin").is_file() and (root / "dumps").is_dir()
        if tool == "script" and (script_ok or self.dry_run):
            return self.runner.run("pubkey", ["--apply", "--key", str(root / self.t.key_path)])
        if self.dry_run:
            self.ui.say("  [dry-run] would write the project key into the camera's RAM (built-in, same method as "
                        "gx80_pubkey_patch.py)")
            return 0
        from .camera import ram_key_apply_builtin
        return ram_key_apply_builtin(self.cam, self.t, prof, self.ui)

    def flash(self, prof: dict, name: str, state: str, i: int, n: int) -> str:
        pkg = prof["packages"][name]
        need_key = state == "stock"
        target = pkg["result_state"]
        if need_key and self.pending_key_problem:
            raise InstallerError(self.pending_key_problem, EXIT_START)

        self._step(f"prepare the card for firmware update {i} of {n}")
        self.prepare_card(prof, f"flash:{name}")

        self._step(f"firmware update {i} of {n}")
        self.ui.say("Put the card in the camera. Take the battery out, wait 10 seconds, put it back (a FULLY "
                    "CHARGED battery).")
        d = self._connect_and_check("pre-update check")
        if not d.supported or d.state != state:
            self.ui.say(f"STOP: the camera is not in the expected state ({STATE_TEXT.get(d.state, d.state)}).")
            return self._stop(EXIT_VERIFY, "the camera changed unexpectedly")
        if not d.battery_ok:
            self.ui.say("STOP: the battery is not full. Charge it completely (until the charger light goes out), "
                        "then start the installer again. Nothing was changed.")
            return self._stop(EXIT_REFUSED, "the battery was not full")

        self.ui.say("Press the PLAYBACK button on the camera. The camera should ask whether to update the "
                    "firmware. Do NOT answer on the camera yet.")
        if not self._yes("Does the camera ask whether to update the firmware?", True):
            self.ui.say("Switch the camera off; nothing was changed. The card may not have been copied correctly: "
                        "start the installer again.")
            return self._stop(EXIT_VERIFY, "the camera did not offer the update")

        self.ui.box([f"FIRMWARE UPDATE {i} OF {n}"]
                    + (["First the installer writes the project's key into the camera's memory over USB",
                        "(memory only; taking the battery out undoes it)."] if need_key else [])
                    + ["Then the camera rewrites its firmware. This takes a few minutes.",
                       "Until it has restarted by itself: do not switch it off, do not open the",
                       "battery or card door, do not touch the cable."])
        self._confirm("UPDATE", "start the update",
                      "if an error appears or the bar stops early, the camera keeps its old firmware: switch it off "
                      "and on and run the installer again. If the camera does not start any more, do not keep "
                      "trying; send the log file.")
        if need_key:
            rc = self._ram_key(prof)
            if rc != 0:
                self.ui.say("STOP: the preparation step failed. On the camera choose No, switch it off and take the "
                            "battery out. Nothing was written to the firmware.")
                return self._stop(EXIT_WRITE if rc == 1 else EXIT_VERIFY, "the camera could not be prepared")
            if self.dry_run and hasattr(self.cam, "simulate_ram_key"):
                self.cam.simulate_ram_key()
        else:
            self.ui.say("Unplug the USB cable now (this update does not need it).")
        self.ui.say("Now choose Yes on the camera and press MENU/SET.")
        seen = self._pause("Wait until the progress bar is full and the camera has restarted by itself. If anything "
                           "else happens, type what you see.")
        if seen and seen.strip().lower() not in ("ok", "done", "y", "yes"):
            self.ui.say("You reported something unexpected. If the bar is still moving, leave the camera alone until "
                        "it stops.")
            return self._stop(EXIT_VERIFY, "the update did not finish normally")
        if self.dry_run and hasattr(self.cam, "simulate_flash"):
            self.cam.simulate_flash(target)
        self._save(f"firmware update {i} of {n} done (camera reported by user)")

        self.ui.say("Do not press PLAYBACK now (the camera would offer the update again; if it does, choose No). "
                    "If the computer shows a USB error, unplug the cable and plug it in again.")
        d = self._connect_and_check("post-update check")
        if not d.supported or d.state != target:
            return self._stop(EXIT_VERIFY, "the camera is not as expected after the update")
        if target == "installed" and not d.loader_ok:
            return self._stop(EXIT_VERIFY, "the SD loader test failed after the update")
        self.ui.say(f"Update {i} checked: OK.")
        return target

    def _stop(self, code: int, what: str):
        self._save(f"stopped: {what}")
        raise InstallerError(f"Installation stopped: {what}.", code)

    def final_card(self, prof: dict) -> None:
        self.prepare_card(prof, "final")

    # ------------------------------------------------------------ verify
    def verify(self, already: Optional[Decision] = None) -> int:
        d = already or self.check()
        if not d.supported:
            self.result_line = "NOT DONE: the camera could not be checked (see PROBLEM above)."
            return d.exit_code
        if d.state != "installed":
            self.result_line = f"NOT INSTALLED: the camera has {STATE_TEXT.get(d.state, d.state)}."
            return EXIT_VERIFY
        st = self.last_facts.loader_status if self.last_facts else None
        extra = "" if d.loader_ok else (f" (loader: opened={st[0] == 0}, tries={st[3]})" if st else "")
        region = {True: " The camera has no regional video restrictions.",
                  False: " The camera still has its regional video restrictions (see REGION-UNLOCK.md).",
                  None: ""}[d.unrestricted]
        self.result_line = "DONE: the project firmware is installed" + extra + "." + region
        return EXIT_OK
