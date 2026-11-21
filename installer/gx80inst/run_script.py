"""Run one of the project's existing scripts unchanged, with the libusb locator shim active.

    python run_script.py <repo>/gx80_pubkey_patch.py --apply

The script runs as __main__ with its own directory first on sys.path, exactly as `python script.py` would.
"""
import os
import runpy
import sys

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.dirname(here))
    from gx80inst import usbshim  # noqa: E402

    usbshim.install()
    target = os.path.abspath(sys.argv[1])
    sys.argv = [target] + sys.argv[2:]
    sys.path[0] = os.path.dirname(target)
    # extra import locations (e.g. the persistent copy of the reference project's tools that gx80_rebuild.py
    # otherwise expects under /tmp/opencode); appended, so the script's own sys.path.insert still wins if present
    for extra in filter(None, os.environ.get("GX80_EXTRA_PATH", "").split(os.pathsep)):
        sys.path.append(extra)
    runpy.run_path(target, run_name="__main__")
