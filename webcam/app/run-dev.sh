#!/bin/sh
# Run the app against the engine in this checkout (development). Needs the .NET 8 SDK and a Python with numpy + Pillow.
HERE="$(cd "$(dirname "$0")" && pwd)"
export PATH="$PATH:$HOME/.dotnet" DOTNET_ROOT="${DOTNET_ROOT:-$HOME/.dotnet}" DOTNET_CLI_TELEMETRY_OPTOUT=1
PY="${GX80_PYTHON:-$HERE/../../../.venv/bin/python}"
[ -x "$PY" ] || PY=python3
export GX80_ENGINE_CMD="$PY -W ignore" GX80_ENGINE_DIR="$HERE/../engine"
exec dotnet run --project "$HERE" -c Release -- "$@"
