# NOVA features in detail

[Home](../README.md) · [First-time installation](installation-first-time.md) · [Using NOVA](using-nova.md) · **Features** · [Languages](languages.md) · [Troubleshooting](troubleshooting.md)

All screenshots come from NOVA's PC simulator, which runs the same menu code as the camera.

**About the "Camera-tested" notes.** NOVA is pre-release. The current build has been tested in an emulator that runs
NOVA against the real camera firmware, and in the PC simulator.

- **Yes** = the feature (or the mechanism behind it) has worked on a real camera in an earlier build.
- **Partly** = the core mechanism has worked on a camera; the rest has only been emulated.
- **Not yet** = emulator only so far.

---

## Contents

- [Film simulations](#film-simulations) · [Grain and texture](#grain-and-texture) · [Tone tuner and colour mixer](#tone-tuner-and-colour-mixer)
- [Real-Time LUTs](#real-time-luts) · [V-Log L, Cinelike, L.Monochrome D](#v-log-l-cinelike-and-lmonochrome-d)
- [Video](#video) · [Overlays](#overlays) · [Exposure and focus](#exposure-and-focus)
- [NOVA's touch menu](#novas-touch-menu) · [S9-style menu](#lumix-s9-style-menu) · [Interface](#interface) · [Tools](#tools)

---

## Film simulations

*Camera-tested: Partly (the 3D colour stage works on the camera; the film tables are emulated).*

Open the shelf from the home screen and browse films like rolls on a shelf: **Colour, Slide, B&W, Cine, Lumix,
Creative**. There are **82 film stocks** and **14 Lumix looks**. Each film is a real 3D colour table applied by the
camera's own colour hardware, on a neutral base.

The detail screen shows the film's **tone curve** compared with the camera and a **24-patch colour chart** computed
from the film itself. **Fine-tune** sets the **strength** (0 = plain camera, 100 = full film) and lets you pick
**other scans of the same stock** where the collection has them.

<p>
  <img src="images/screens/film-shelf.png" alt="Film shelf" width="49%">
  <img src="images/screens/film-detail.png" alt="Film detail screen" width="49%">
</p>
<p>
  <img src="images/screens/film-finetune.png" alt="Film fine-tune" width="49%">
  <img src="images/screens/s9-nova.png" alt="Film settings in the S9 menu" width="49%">
</p>

A few stocks have no freely licensed source; they are NOVA's own recipes and are labelled **"recipe"** on the shelf.

## Grain and texture

*Camera-tested: Not yet.*

- **Grain (photos):** *Film default* (each film has its own), *Off, Low, Standard, High*.
- **Grain type:** **Lumix** – a fine film grain computed by NOVA, luma-only – or **Rough**,
  the camera's own grain stage. JPEG only; RAW files are never touched. Adds about a second per JPEG.
- **Texture (video / live):** less noise reduction and more detail, so the sensor's own noise shows. Not film grain.

## Tone tuner and colour mixer

*Camera-tested: Partly.*

**Tone tuner:** contrast, shadows, highlights, midtones, black and white level, with a live curve next to the
camera's own. **Colour mixer:** saturation and hue for eight colour bands.

<p>
  <img src="images/screens/tone-tuner.png" alt="Tone tuner" width="49%">
  <img src="images/screens/colour-mixer.png" alt="Colour mixer" width="49%">
</p>

## Real-Time LUTs

*Camera-tested: Yes for the LUT stage (live view and JPEG); `.cube` conversion: emulated.*

Like the Real-Time LUTs of newer Lumix cameras (called **Live LUT** in NOVA's menu):

- **300+ built-in LUTs** (film stocks, looks, false colour) plus two built-in V-Log LUTs.
- **Your own LUTs:** standard `.cube` files (2 to 65 points) from a `LUTS` folder on the card, converted by the camera.
- **Base:** *Camera style* (the LUT goes on top of your Photo Style or film) or *V-Log L* (for LUTs made for V-Log).
- **Opacity** 0–100 %, and a **preview** of the colour chart through the whole chain.

<p>
  <img src="images/screens/lut.png" alt="Live LUT page" width="49%">
  <img src="images/screens/lut-vlog.png" alt="Live LUT applied with preview" width="49%">
</p>

**Adding your own LUTs**

1. Create a folder called `LUTS` at the top level of the card.
2. Copy your `.cube` files into it and give them **short names**: up to 8 characters, extension **`.CUB`**.
   Example: `Kodak 2383 Print.cube` → `K2383.CUB`.
3. Open *Live LUT* – your files are listed under **On the card**.

NOVA never changes or deletes files in this folder.

## V-Log L, Cinelike and L.Monochrome D

*Camera-tested: Partly (the V-Log L curve was measured on the camera).*

- **V-Log L** – the real V-Log L curve with its V-Gamut LUT, and **V-Log L (709 colour)**. Expose about −1⅔ EV.
- **Cinelike D / V in Photo Style** – the camera's two hidden styles appear in its own Photo Style menu with their
  names and icons.
- **L.Monochrome D in Photo Style** – the camera's L.Monochrome gets Panasonic's L.Monochrome D curve
  (the name in the camera menu stays "L.Monochrome"). Also on the B&W shelf as a film.

## Video

<p>
  <img src="images/screens/video.png" alt="Video page" width="49%">
  <img src="images/screens/video-more.png" alt="Video page, Synchro Scan and audio" width="49%">
</p>

| Feature | What it does | Camera-tested |
|---|---|---|
| **Open gate 4:3 24p** | 3328×2496 at 24p from almost the whole sensor height (crop 1.11). Set *Rec Quality* to 4K 24p and *Aspect Ratio* to 4:3 first. Not with 4K Photo. | Yes (earlier build) |
| **4K 24p** | *24.00p (crop)*, *23.98p full width*, *24.00p full width* (16:9). Set *Rec Quality* 4K 24p first. Includes a fix so the camera plays 24.00p files back. | Partly |
| **4K bitrate** | 125 / 150 / 200 Mbps for all 4K modes, including 4K 24p and open gate. Needs a V60+ card. | Not yet |
| **Hidden quality** | FHD 60p / 30p / 24p 200 Mbps ALL-Intra, FHD 100 Mbps and 50 Mbps, HD 720 60p (MP4). Set back to *Camera menu* before switching off. | Not yet |
| **Remove 29:59 limit** | Record longer than 29 minutes 59 seconds. | Not yet |
| **Synchro Scan** | Shutter = 1 / frequency in 0.1 Hz steps (Creative Video mode) against banding from screens and lights. Peek with DISP. and turn the dial to tune it. | Not yet |
| **Auto level control off** | Fixed microphone gain: no pumping (watch for clipping). | Not yet |
| **Ultraviolet** | A creative "purple dream" colour effect for the open gate (swaps the sensor's colour phase). | Not yet |

<p>
  <img src="images/screens/video-4k24p.png" alt="4K 24p choices" width="32%">
  <img src="images/screens/video-bitrate.png" alt="4K bitrate choices" width="32%">
  <img src="images/screens/video-hidden-quality.png" alt="Hidden quality choices" width="32%">
</p>

Open gate, 4K 24p and hidden quality exclude each other; NOVA tells you why when something cannot be switched on
(for example while recording).

## Overlays

*Camera-tested: Not yet.*

- **Frame guide:** 2.39:1, 2:1, 1.85:1, 16:9, 4:3, 1:1, 4:5, 9:16.
- **Outside the frame:** darkens what the guide crops away (20 % … black).
- **Safe area:** 90 % (action) or 80 % (title).
- **Red frame while recording** and a **status chip** with the active look (in *Interface*).

Overlays are drawn only where the camera shows nothing, so they never cover the camera's own information.

<p>
  <img src="images/screens/overlays.png" alt="Overlays page" width="49%">
  <img src="images/screens/frame-guides.png" alt="Frame guide choices" width="49%">
</p>

## Exposure and focus

*Camera-tested: Not yet.*

- **Exposure comp. in M** – the camera's exposure compensation works in M (useful with Auto ISO).
- **Min. shutter speed** for Auto ISO, **ISO Auto lower / upper limit** (photo) and **upper limit** (video).
- **Exposure offset adjust** per metering mode.
- **AF point scope** – magnify the AF point (Fn function).
- **Night mode** – red monitor / viewfinder for the dark (in *Interface*).
- **NOVA Fn** – two Fn assignments that can run one of 32 NOVA functions: AF point scope, night mode, 11 one-press
  white balances, 10 one-press Photo Styles, video record, record/playback, operation lock and more.
- **Save camera settings** to the card (`NOVACSnn.BIN`) and **check** them (*Tools*).

These features are applied only when you switch them on, or at every start if you turn on **Apply at start-up**.

<p>
  <img src="images/screens/exposure.png" alt="Exposure and focus page" width="49%">
  <img src="images/screens/exposure-picker.png" alt="Minimum shutter speed picker" width="49%">
</p>

## NOVA's touch menu

*Camera-tested: Partly (the menu, buttons and film loading ran on the camera in the first build).*

Large tiles on the home screen, 86-pixel rows, sheets with big − / + buttons and hold-to-repeat, chip pickers,
momentum scrolling and a swipe from the left edge to go back. **Peek** (DISP.) shrinks the menu to one line so you
can see the picture while you adjust.

<p>
  <img src="images/screens/home.png" alt="Home screen" width="49%">
  <img src="images/screens/adjust-sheet.png" alt="Adjust sheet" width="49%">
</p>

## Lumix S9-style menu

*Camera-tested: Not yet.*

Turn it on in *Interface > Menu style > Lumix S9*. A short MENU press then opens one modern menu with:

- **all 145 camera settings** in the tabs Photo, Video, Custom, Setup and Playback;
- a **NOVA** tab with every NOVA page;
- **My Menu** – add, sort and delete your favourite items (saved on the card).

Holding MENU still opens NOVA's own menu. Settings that need the camera's own screen open it and return to the same
row.

<p>
  <img src="images/screens/s9-photo.png" alt="S9 menu, Photo tab" width="49%">
  <img src="images/screens/s9-popup.png" alt="S9 menu pop-up" width="49%">
</p>
<p>
  <img src="images/screens/s9-mymenu.png" alt="S9 My Menu" width="49%">
  <img src="images/screens/s9-video.png" alt="S9 menu, Video tab" width="49%">
</p>
<p>
  <img src="images/screens/s9-nova-popup.png" alt="NOVA setting in the S9 menu" width="49%">
  <img src="images/screens/s9-interface.png" alt="NOVA Interface page in the S9 menu" width="49%">
</p>

## Interface

- **Language** – *Auto* follows the camera's language. See [Languages](languages.md).
- **Menu style** – NOVA or Lumix S9; **S9 menu guide line**; **S9 selection colour** (yellow or amber).
- **Accent colour** – Lumix yellow, Leica red, Teal, Mono.
- **Open NOVA with** – hold MENU, DISP. or Fn1 (a short press keeps its normal function).
- **Status chip in live view**, **Start-up indicator** (Off / LED / Screen / LED + Screen), **Touch control**.
- **Camera menu theme** *(experimental)* – restyles the camera's own menus like recent Lumix bodies, in five steps
  (colours, flat images, black background, typeface, S9 rows).

<p>
  <img src="images/screens/interface.png" alt="Interface page" width="49%">
  <img src="images/screens/startup-ready.png" alt="NOVA ready chip in live view" width="49%">
</p>

## Tools

- **NOVA settings** – shows that settings are saved automatically (`NOVA.CFG`).
- **Reset NOVA settings** – everything back to default (asks first).
- **USB webcam** *(experimental, not yet tried on a camera)* – 640×480 MJPEG over the USB cable. On the computer run
  `tools/webcam/gx80cam.py` (Linux virtual webcam via v4l2loopback, or an MJPEG stream for OBS on Windows / macOS).
- **Save / restore camera settings** – save the camera's settings to the card (`NOVACSnn.BIN`), check or delete a saved
  file. Restoring from the card is not in this build.
- **About** – NOVA version, firmware and the camera's **shutter count**.

<p>
  <img src="images/screens/tools.png" alt="Tools page" width="49%">
</p>
