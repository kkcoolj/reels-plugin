"""Build dist/reels-plugin.zip, the file people upload in the Claude desktop app
(Customize > Plugins > Add > Upload plugin). Run from the repo root after changing plugins/reels:

    python3 scripts/build_zip.py          # rebuild the zip
    python3 scripts/build_zip.py --check  # fail if the zip is out of date (CI runs this)
"""
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = "plugins/reels"
OUT = ROOT / "dist" / "reels-plugin.zip"
STAMP = (2026, 12, 2, 0, 0, 0)


def plugin_files():
    names = subprocess.check_output(["git", "ls-files", PLUGIN], cwd=ROOT, text=True).split("\n")
    return {"reels/" + n[len(PLUGIN) + 1:]: (ROOT / n).read_bytes() for n in sorted(filter(None, names))}


def build(files):
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arc, data in files.items():
            zi = zipfile.ZipInfo(arc, date_time=STAMP)
            zi.create_system = 3
            zi.external_attr = (0o100755 if arc.endswith(".sh") else 0o100644) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
    print(f"wrote {OUT.relative_to(ROOT)}: {len(files)} files, {OUT.stat().st_size:,} bytes")


def check(files):
    if not OUT.exists():
        sys.exit(f"FAIL {OUT.relative_to(ROOT)} is missing. Run: python3 scripts/build_zip.py")
    with zipfile.ZipFile(OUT) as z:
        have = {n: z.read(n) for n in z.namelist()}
    if have != files:
        changed = sorted(set(have) ^ set(files) | {n for n in set(have) & set(files) if have[n] != files[n]})
        sys.exit("FAIL dist/reels-plugin.zip is out of date (" + ", ".join(changed[:8]) + "). Run: python3 scripts/build_zip.py")
    print(f"OK {OUT.relative_to(ROOT)} matches {PLUGIN} ({len(files)} files)")


if __name__ == "__main__":
    (check if "--check" in sys.argv else build)(plugin_files())
