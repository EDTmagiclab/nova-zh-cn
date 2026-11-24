#!/usr/bin/env python3
"""Read-only word backup of a Lumix stored-bank area (opcode 0x38)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from gx80_usb_probe import LibUSB


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("area", type=lambda s: int(s, 0))
    ap.add_argument("start", type=lambda s: int(s, 0))
    ap.add_argument("count", type=lambda s: int(s, 0))
    ap.add_argument("output", type=Path)
    ap.add_argument("--delay", type=float, default=0.01)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    have_words = 0
    if args.resume and args.output.exists():
        size = args.output.stat().st_size
        if size % 2:
            print("error: partial backup has an odd byte count", file=sys.stderr)
            return 2
        have_words = size // 2
    if have_words > args.count:
        print("error: partial backup exceeds requested count", file=sys.stderr)
        return 2
    start = args.start + have_words
    remaining = args.count - have_words
    mode = "ab" if have_words else "wb"
    usb = LibUSB()
    try:
        usb.open(0x04DA, 0x2370)
        with args.output.open(mode, buffering=0) as out:
            for i in range(remaining):
                index = start + i
                value = usb.exchange_word(index, args.area, args.delay)
                out.write(value.to_bytes(2, "little"))
                if i % 512 == 0 or i + 1 == remaining:
                    print(f"area=0x{args.area:02x} index=0x{index:04x} "
                          f"{have_words + i + 1}/{args.count}", file=sys.stderr)
        data = args.output.read_bytes()
        report = {
            "area": f"0x{args.area:02x}",
            "start_index": f"0x{args.start:04x}",
            "words": len(data) // 2,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "path": str(args.output),
        }
        args.output.with_suffix(args.output.suffix + ".json").write_text(
            json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        usb.close()


if __name__ == "__main__":
    raise SystemExit(main())
