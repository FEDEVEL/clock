"""Build the GitHub Pages site with a firmware release: the setup page and release/ next to it.

  python tools/make_release.py VERSION OUT_DIR [--notes "line 1" --notes "line 2"]

OUT_DIR/index.html and OUT_DIR/clock_setup.html   the setup page
OUT_DIR/release/manifest.json                     version, notes, files (size + CRC-32), min CircuitPython
OUT_DIR/release/files/<name>                      the firmware copy (fdvl_version.py says VERSION)

The copy is every .py of "RP2040 Files" except the files an update never replaces (code.py is the
loader; boot.py, safemode.py run outside it). Run by .github/workflows/pages.yml for a tag fw-VERSION.
"""
import argparse
import json
import pathlib
import re
import shutil
import zlib

FW = pathlib.Path(__file__).resolve().parent.parent / "RP2040 Files"
NOT_IN_A_COPY = ("boot.py", "code.py", "safemode.py")
MIN_CIRCUITPYTHON = "10.3.0"


def build(version, out, notes=()):
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}(\.[0-9]+)?", version):
        raise SystemExit("version must look like 2027.01.05 or 2027.01.05.2")
    out = pathlib.Path(out)
    files_dir = out / "release" / "files"
    if out.exists():
        shutil.rmtree(out)
    files_dir.mkdir(parents=True)
    manifest = {"version": version, "min_circuitpython": MIN_CIRCUITPYTHON, "notes": list(notes), "files": []}
    for p in sorted(FW.glob("*.py")):
        if p.name in NOT_IN_A_COPY:
            continue
        data = p.read_bytes()
        if p.name == "fdvl_version.py":
            data = (p.read_text().replace('VERSION = "dev"', 'VERSION = "{}"'.format(version))).encode()
            assert version.encode() in data, "fdvl_version.py has no VERSION = \"dev\" line"
        (files_dir / p.name).write_bytes(data)
        manifest["files"].append({"name": p.name, "size": len(data), "crc": zlib.crc32(data)})
    (out / "release" / "manifest.json").write_text(json.dumps(manifest, indent=1))
    page = FW / "clock_setup.html"
    shutil.copy(page, out / "clock_setup.html")
    shutil.copy(page, out / "index.html")
    (out / ".nojekyll").write_text("")
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("out")
    ap.add_argument("--notes", action="append", default=[])
    a = ap.parse_args()
    m = build(a.version, a.out, a.notes)
    print("release {}: {} files, {} bytes".format(m["version"], len(m["files"]), sum(f["size"] for f in m["files"])))
