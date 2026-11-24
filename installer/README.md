# NOVA Installer: engine

The Python engine behind the NOVA Installer app (`../app`). Standard library only; each release package bundles its own
Python 3.12 and libusb.

- `gx80inst/` the engine · `data/targets.json` supported firmware versions · `project/` the files it runs (USB tools,
  signing, loader, project key) · `tests/` unit tests · `licenses/`, `udev/`, `libusb-pins.txt`
- Run the guided installation as text: `python3 -m gx80inst wizard` (rehearsal: `install --dry-run`)
- Run the protocol the app speaks, on a simulated camera: `python3 -m gx80inst engine --demo`
- Tests: `cd tests && python3 -m unittest discover -s . -t .`
- Build the packages: `python3 ../tools/release/build_installers.py`

Everything is explained in [../developer/INSTALLER.md](../developer/INSTALLER.md); the user guide is
[../docs/installation-first-time.md](../docs/installation-first-time.md).
