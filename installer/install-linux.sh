#!/bin/sh
# GX80 first-time installer - Linux launcher.
# Double-click (choose "Run in terminal") or run:  sh install-linux.sh  [extra installer arguments]
# Needs: python3 (3.8+) and libusb-1.0, both present on most distributions. Optional: a udev rule so the
# camera's service interface (USB 04da:2370) can be used without root; this script offers to install it.
cd "$(dirname "$0")" || exit 2
HERE=$(pwd)
RAN=
RULE_SRC="$HERE/udev/60-gx80-service.rules"
RULE_DST="/etc/udev/rules.d/60-gx80-service.rules"

say() { printf '%s\n' "$*"; }
finish() {
    code=$1
    say ""
    if [ "$code" -eq 0 ]; then say "Finished (exit code 0)."; else say "Finished with exit code $code."; fi
    if [ -n "$RAN" ] && [ "$code" -ne 0 ]; then say "The log file is in $HERE/logs/"; fi
    if [ -t 0 ]; then printf 'Press Enter to close this window. '; read -r _; fi
    exit "$code"
}

PY=""
for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
        PY=$c; break
    fi
done
if [ -z "$PY" ]; then
    say "Python 3.8 or newer is needed. Install it with your package manager, for example:"
    say "  Debian/Ubuntu: sudo apt install python3      Fedora: sudo dnf install python3      Arch: sudo pacman -S python"
    finish 2
fi

if ! "$PY" -c 'import ctypes.util, sys; sys.exit(0 if ctypes.util.find_library("usb-1.0") else 1)'; then
    say "libusb-1.0 is needed to talk to the camera. Install it, for example:"
    say "  Debian/Ubuntu: sudo apt install libusb-1.0-0      Fedora: sudo dnf install libusb1      Arch: sudo pacman -S libusb"
    finish 2
fi

if [ "$(id -u)" -ne 0 ] && ! grep -qs "2370" /etc/udev/rules.d/*.rules; then
    say "To use the camera without root, Linux needs a udev rule for USB device 04da:2370."
    say "This would copy $RULE_SRC to $RULE_DST (needs your password, uses sudo) and reload udev."
    printf 'Install the udev rule now? [y/N] '
    read -r ans
    case "$ans" in
        y|Y|yes|YES)
            if sudo cp "$RULE_SRC" "$RULE_DST" && sudo udevadm control --reload-rules && sudo udevadm trigger; then
                say "udev rule installed. If the camera is already connected, unplug and replug it."
            else
                say "Could not install the udev rule. You can do it by hand:"
                say "  sudo cp '$RULE_SRC' '$RULE_DST' && sudo udevadm control --reload-rules"
            fi ;;
        *) say "Skipped. Without the rule the installer will report 'access denied' when it opens the camera." ;;
    esac
fi

[ $# -eq 0 ] && set -- wizard
RAN=1
"$PY" -m gx80inst "$@"
finish $?
