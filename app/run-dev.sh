#!/bin/sh
# Developer launcher: builds the app and runs it against the installer in this checkout.
#   ./run-dev.sh          real installer (needs the camera)
#   ./run-dev.sh demo     simulated camera and card: nothing is read or written
export DOTNET_ROOT="$HOME/.dotnet" PATH="$HOME/.dotnet:$PATH" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
HERE=$(cd "$(dirname "$0")" && pwd)
dotnet build -c Release "$HERE" 2>&1 | grep -E "error|Build succeeded" || exit 1
export GX80_ENGINE_DIR="$HERE/../installer"
if [ -x "$HERE/../../.venv/bin/python" ]; then PY="$HERE/../../.venv/bin/python"; else PY=python3; fi
export GX80_ENGINE_CMD="$PY -W ignore -m gx80inst"
[ "$1" = demo ] && export GX80_AUTOSTART=demo
exec "$HERE/bin/Release/net8.0/NOVA-Installer"
