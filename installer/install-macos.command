#!/bin/sh
# GX80 first-time installer - macOS launcher. Double-click it in Finder.
# (If macOS refuses to open it: right-click > Open, or run  chmod +x install-macos.command  once in Terminal.)
# The one thing to install yourself: Python 3 from https://www.python.org/downloads/ (3.8 or newer).
# On first use this script creates a private Python environment next to it (.venv) and downloads libusb
# there (Python package "libusb-package", pinned with hashes in requirements-launcher.txt; needs internet once).
# Nothing else on the Mac is changed.
cd "$(dirname "$0")" || exit 2
HERE=$(pwd)
RAN=
LIBUSB_PKG="libusb-package==1.0.26.4"

say() { printf '%s\n' "$*"; }
finish() {
    code=$1
    say ""
    if [ "$code" -eq 0 ]; then say "Finished (exit code 0)."; else say "Finished with exit code $code."; fi
    if [ -n "$RAN" ] && [ "$code" -ne 0 ]; then say "The log file is in $HERE/logs/"; fi
    printf 'Press Enter to close this window. '; read -r _
    exit "$code"
}

PY=""
for c in python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
        PY=$c; break
    fi
done
if [ -z "$PY" ]; then
    say "Python 3.8 or newer is needed. Install it from https://www.python.org/downloads/ and run this again."
    say "(If macOS offers to install the 'command line developer tools', that also provides python3.)"
    finish 2
fi

if [ ! -x "$HERE/.venv/bin/python" ]; then
    say "First start: creating a private Python environment in $HERE/.venv ..."
    "$PY" -m venv "$HERE/.venv" || { say "Could not create the environment."; finish 2; }
fi
VPY="$HERE/.venv/bin/python"
if ! "$VPY" -c 'import libusb_package' 2>/dev/null; then
    say "Downloading libusb (Python package $LIBUSB_PKG) ..."
    "$VPY" -m pip install --disable-pip-version-check -q --require-hashes --only-binary=:all: \
        -r "$HERE/requirements-launcher.txt" || {
        say "Download failed. Check the internet connection, or install libusb with Homebrew (brew install libusb)."
        finish 2; }
fi

[ $# -eq 0 ] && set -- wizard
RAN=1
"$VPY" -m gx80inst "$@"
finish $?
