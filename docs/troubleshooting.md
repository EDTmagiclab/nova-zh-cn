# Troubleshooting

[Home](../README.md) · [First-time installation](installation-first-time.md) · [Using NOVA](using-nova.md) · [Features](features.md) · **Troubleshooting**

## NOVA does not appear when I switch on

- Is `GX80LDR.BIN` at the **top level** of the card, next to `DCIM` – not inside a folder like `NOVA-0.9.0\`?
- Is the name exactly `GX80LDR.BIN`? Some computers hide extensions, so it may really be `GX80LDR.BIN.bin`.
- Were you holding **DISP.** while switching on? That skips NOVA for one start.
- Is *Interface > Start-up indicator* set to *Off*? Then NOVA starts silently – hold MENU/SET to check.
- Run `python nova_card.py status <card>`: it reports missing or damaged files. Reinstall if it does.
- NOVA only works on a camera that was **prepared once** – see the [first-time installation](installation-first-time.md).
- NOVA must match your camera's **firmware version** (MENU > Setup > Version Disp.). A NOVA built for another version
  stays switched off on purpose.

## NOVA was skipped after a failed start

If a start with NOVA does not finish – the camera froze, or the battery was pulled – the **next** start skips NOVA,
so the camera starts normally. This is a safety feature.

- Switch off and on again: NOVA tries again (and says so in the chip).
- If it keeps happening, reinstall with `nova_card.py install`, then reset the settings (delete `NOVA.CFG`).
- Please report it, with the NOVA version (`nova_card.py status`) and what you did just before.

## NOVA is in English although I chose another language

- `NOVALANG.BIN` must be on the card (top level).
- *Interface > Language* = *Auto* follows the camera. If the camera's language is not translated yet, NOVA shows
  English. Pick a language by hand.

## A video mode will not switch on

NOVA explains the reason in a short message. The usual ones:

- **Open gate** needs *Rec Quality* = 4K 24p and *Aspect Ratio* = 4:3, and does not work with 4K Photo.
- **4K 24p** needs *Rec Quality* = 4K 24p first; the full-width variants need *Aspect Ratio* 16:9.
- Open gate, 4K 24p and hidden quality cannot be combined.
- Nothing can be switched while recording, or without MP4.
- **Synchro Scan** works in Creative Video mode (S or M).

## Recording stops, or the high-bitrate modes fail

The card is probably too slow. Use a **V60 or faster** card from a reputable brand, formatted **in the camera**, not
almost full, and not a counterfeit (fake cards report more speed and space than they have).

## My own LUT is not listed

- The folder must be called `LUTS`, at the top level of the card.
- File names must be short: up to 8 characters plus `.CUB` (the camera cannot list long names).
- The file must be a standard 3D `.cube` LUT (2 to 65 points per side).

## `nova_card.py` says the folder "does not look like a camera SD card"

Point it at the card's top folder (`E:\`, `/Volumes/LUMIX`, …). On a brand-new card take one photo first so the
`DCIM` folder exists, or add `--force` if you are sure.

## I want my camera back exactly as before

Take the card out, or delete `GX80LDR.BIN`. That is all NOVA needs. Going back to Panasonic's original firmware (the
first-time preparation) is described, but **not yet tested**, in
[installation-first-time.md](installation-first-time.md#undoing-it).

## Still stuck?

Open an issue on the project page with your camera model, firmware version, NOVA version and what you see.
<!-- TODO(owner): link to the issue tracker / community channel -->
