# Preparing your Lumix GX80 / GX85 / GX7 Mark II for NOVA (first-time installation)

[Home](../README.md) · **First-time installation** · [Using NOVA](using-nova.md) · [Features](features.md) · [Troubleshooting](troubleshooting.md)

> **Unofficial community modification. No warranty. Not affiliated with Panasonic.**
> This replaces your camera's firmware with a modified firmware made by the NOVA project. It is not made, endorsed or
> supported by Panasonic. "Panasonic" and "Lumix" are trademarks of Panasonic Holdings Corporation. There is **no
> warranty of any kind**; if your camera is damaged, nobody is responsible but you. It may void your warranty.

You do this **once per camera**, with the camera connected to a computer. After that you never need the computer for
NOVA again: NOVA and its updates are plain files on the SD card (see [After installing](#after-installing)).

---

## In one paragraph

The installer puts the NOVA project's firmware on your camera: Panasonic's own firmware (1.2 or 1.3, whichever your
camera has) with three small changes: (1) the camera accepts firmware files signed with the NOVA project's key instead
of Panasonic's, (2) when it starts, the camera runs a file called `GX80LDR.BIN` from the SD card if there is one (that
file is NOVA), (3) nothing else. You do not choose anything: the installer finds out which camera and firmware you have.

## Which cameras

| Camera | |
|---|---|
| DMC-GX80, DMC-GX85, DMC-GX7 Mark II with Panasonic firmware **1.2** | Supported. Version 1.2 is what the developer's camera runs. |
| The same cameras with Panasonic firmware **1.3** | Supported, but **not yet tested on any camera** (see [What has been tested](#what-has-been-tested)). |
| Any other firmware version | First update the camera to Panasonic's official 1.3 the normal way, then run the installer. |
| Any region | Accepted. Only a European **EG** camera has been done so far; the installer tells you if yours is the first of its region. |

You can see the firmware version on the camera: **MENU > Setup > Version Disp.** You do not need to: the installer
reads it, and refuses anything it cannot identify.

## The risks, plainly

- **While the camera rewrites its firmware it must not lose power.** If the battery runs out or is taken out, or the
  camera is switched off during that time, it may never start again, and **no way to repair it without Panasonic
  service is known.** The installer only starts when the camera reports a full battery.
- The camera rewrites its firmware **twice** during the installation.
- It has been done on **one** camera so far (firmware 1.2, region EG). Firmware 1.3 has only been checked on a
  computer.
- Going back to Panasonic's original firmware has **never been tested** (see [Undoing it](#undoing-it)).

### Security: please read

- After installation your camera accepts **any firmware file signed with the NOVA project key**. That key is public,
  so **anyone can make such a file**. Install only files from sources you trust, and **compare their SHA-256 hash with
  the one published in the official repository**. The installer checks the files it installs.
- There are **no automatic or over-the-air updates**. Nothing changes unless you put a file on the card yourself and
  confirm an update on the camera.
- A `GX80LDR.BIN` on the card runs with full access to the camera at every start. Use only official NOVA releases.

---

## What you need

- The camera, its **fully charged** battery (charge until the charger light goes out) and its USB cable.
- Its SD card, **formatted in the camera** (MENU > Setup > Format; this erases the card) with **one photo taken**
  afterwards, and at least 1 GB in size. A card reader on the computer.
- The complete installer folder (`installer/` of a NOVA installer download). <!-- TODO(owner): the installer download (with its firmware packages) is not published yet -->

### Windows 10 / 11
1. Install **Python 3** from [python.org](https://www.python.org/downloads/). During setup tick **"Add python.exe to
   PATH"**. This is the only thing you install yourself.
2. The camera needs the **WinUSB** driver for its service connection: install [Zadig](https://zadig.akeo.ie/),
   connect the camera (switched on as in step 2 below), choose *Options > List All Devices*, select the device with
   ID **04DA 2370**, choose **WinUSB**, click *Install Driver*. Only for that device. *(Not yet tested.)*
3. Double-click **`install-windows.bat`** in the `installer` folder. The first time it needs the internet for a minute
   (it downloads the USB library into its own folder; nothing else on the PC changes).

### macOS
1. Install **Python 3** from [python.org](https://www.python.org/downloads/).
2. Double-click **`install-macos.command`** in the `installer` folder. If macOS refuses: right-click it, choose
   *Open*. The first time it needs the internet for a minute. *(Not yet tested on a Mac.)*

### Linux
1. Double-click **`install-linux.sh`** and choose "Run in terminal" (or run `sh install-linux.sh`).
2. If it says Python or libusb is missing, it shows the one command to install it.
3. When it offers the **USB permission rule**, answer `y` (it asks for your password once).

**Before connecting the camera** you can check your computer: in the `installer` folder run
`python3 -m gx80inst selftest` (Windows: `.venv\Scripts\python -m gx80inst selftest`). It must end with **READY**.

---

## What happens (the installer guides you through every step)

The installer shows **"Step X of N"** and tells you exactly what to do. You only handle the camera, the cable, the
battery and the card, and you type `UPDATE` once before each of the two firmware updates.

1. **Computer check.** Done automatically.
2. **Connect the camera.** USB cable into the computer (not a hub), mode dial on **P**, switch on. If it is not found,
   the installer tells you to switch on while holding **PLAYBACK + AF/AE LOCK + RIGHT arrow** (Panasonic's service
   start; it ends when you switch off).
   *You see:* the installer prints model, region, firmware version, battery. If something is not right it says what
   and how to fix it, and nothing has been changed.
3. **Calibration copy.** The installer reads (does not change) the camera's factory calibration and keeps it in
   `installer/backups/`. Keep that file private.
4. **Card for update 1.** Put the card in the computer. The installer finds it, checks it, moves other files in its
   top folder into `GX80HOLD`, copies the firmware file and checks the copy. Eject the card, put it in the camera.
5. **Update 1.** Battery out for 10 seconds and back in, switch on, press **PLAYBACK**.
   *You see on the camera:* a question whether to update the firmware. Do not answer yet. The installer explains what
   happens; type `UPDATE`; then choose **Yes** on the camera. A progress bar fills, the camera restarts by itself.
   **Do not touch anything until it has restarted.**
6. **Card for update 2** and **update 2**, the same way (this one needs no USB cable; the installer tells you when to
   unplug it).
7. **Final check.** Battery out and in once more; the installer checks everything.
8. **Card clean-up.** The installer removes its temporary files from the card, and can put NOVA on it.
9. **Region / video restrictions (optional, by hand).** If your camera still has its regional video restrictions
   (the developer's camera has none), follow the service-menu procedure in [region-unlock.md](region-unlock.md),
   written by the project owner. The camera and NOVA also work without it, with your region's restrictions.

**How to check it worked:** the last line says **DONE**. Later you can run `python3 -m gx80inst verify` at any time;
it only reads the camera.

**If anything goes wrong**, the installer stops, shows a **WHAT TO DO NOW** screen and ends with one line saying
what happened and what to do next. If you close the window or pull the cable, just start it again: it remembers where
it stopped and looks at the camera before doing anything. It never updates an already-installed camera again, and it
refuses to run twice at the same time.

**Send the log file** (path on the last line, folder `installer/logs/`) when you ask for help.

### Advanced (optional)
```
python3 -m gx80inst selftest                 check the computer
python3 -m gx80inst check                    read-only camera check
python3 -m gx80inst install --dry-run        rehearsal with a simulated camera; nothing is changed
python3 -m gx80inst verify                   read-only: is the project firmware installed?
```
Exit codes: 0 done, 1 a check failed, 2 could not start, 3 camera not supported, 4 a write failed part-way,
5 stopped by you.

---

## What has been tested

| | Status |
|---|---|
| Firmware 1.2, region EG | the same two updates were done on the developer's camera |
| Firmware 1.3 | only on a computer: the 1.3 files were rebuilt identically, contain exactly the intended changes, and the camera's own 1.3 update code, run in an emulator, accepts them only with the project key. **Never on a camera.** |
| Regions other than EG, GX85 and GX7 Mark II | never; the same firmware serves all of them according to Panasonic's service manual |
| The installer on Linux | automatic tests; never with a camera |
| The installer on Windows | automatic tests run with Windows Python on a Windows-compatibility layer (Wine), not on real Windows; never with a camera |
| The installer on macOS | never run on a Mac |

### First run on your camera: what to watch
- At the camera check: model, region and firmware are printed and there is no PROBLEM line.
- At each update: the camera asks to update **after you press PLAYBACK**; if it does not, stop (nothing was changed).
- During the bar: it fills completely and the camera restarts by itself. If it stops early or shows an error, leave
  the camera until nothing moves, then tell the installer what you saw.
- Firmware 1.3: you are among the first. Go slowly; read every message.
- Region other than EG: check afterwards that the camera's video menus offer the same modes as before.

---

## Undoing it

- **Turning NOVA off:** take the card out, or delete or rename `GX80LDR.BIN` on it. The camera then starts without
  running anything from the card.
- **Going back to Panasonic's firmware:** after installation the camera refuses Panasonic's own update files. A
  project-signed copy of Panasonic's original firmware exists for each version, installed like an update. In the
  emulator the camera accepts it, and afterwards it would accept Panasonic's files again. **This has never been done
  on a camera** and has the same power-loss risk. Ask the project before trying it.
- Your settings and calibration go through the update like with Panasonic's own updates (on the developer's camera
  they were intact). The calibration copy from step 3 is kept; there is no tested tool to write it back.

---

## After installing

1. Put the NOVA files on the SD card: let the installer do it at the end, or follow [Using NOVA](using-nova.md#installing-nova-on-the-card).
   **Use the NOVA release for your firmware version** (1.2 or 1.3); the installer refuses a release built for the
   other version.
2. Put the card in the camera and switch on. NOVA starts from the card.
3. **Updating NOVA means replacing those files on the card** with the files of a newer release. You never need this
   installer again for that.
