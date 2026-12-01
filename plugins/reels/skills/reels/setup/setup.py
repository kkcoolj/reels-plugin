"""Reels setup, step two. Started by setup.sh (Mac) or setup.ps1 (Windows) with a Python 3.12 that uv fetched.

Puts everything in one folder (default ~/Reels, or $REELS_HOME):
  Reels/inbox, projects, finished, done-raw     the creator's folders
  Reels/.tools/{bin,venv,models,fonts}          the editing tools
  Reels/.tools/tools.json                       where each tool lives (read by every other step)
  Reels/TOOLS.md                                the same, for people

Prints one STATUS line per tool, then READY when every required tool passed a real test.
Run again any time: it only fetches what is missing.
  python setup.py            install what is missing, then test
  python setup.py --check    test only, install nothing
"""
import gzip
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

VERSION = "0.2.0"
WIN = os.name == "nt"
EXE = ".exe" if WIN else ""

HOME = Path(os.environ.get("REELS_HOME") or (Path.home() / "Reels")).expanduser()
TOOLS = HOME / ".tools"
BIN = TOOLS / "bin"
VENV = TOOLS / "venv"
MODELS = TOOLS / "models"
FONTS = TOOLS / "fonts"
UV = TOOLS / "uv" / ("uv.exe" if WIN else "uv")
VPY = VENV / ("Scripts/python.exe" if WIN else "bin/python")

FFMPEG_TAG = "b6.1.1"  # github.com/eugeneware/ffmpeg-static: one static file per OS, no installer
PARAKEET = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
PARAKEET_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{PARAKEET}.tar.bz2"
INTER_URL = "https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip"
PACKAGES = [
    "numpy>=1.26,<2",        # MediaPipe 0.10.14 is built against NumPy 1.x
    "scipy>=1.11,<1.15",
    "pillow>=10,<12",
    "sherpa-onnx==2.0.3",
    "yt-dlp",
]
MEDIAPIPE = "mediapipe==0.10.14"   # also brings OpenCV (opencv-contrib-python)
OPENCV_FALLBACK = "opencv-python-headless>=4.9,<4.11"

CHECK_ONLY = "--check" in sys.argv
results = []  # (tool, version, status, note)


def say(msg):
    print(msg, flush=True)


def status(tool, version, ok, note=""):
    results.append((tool, version, "PASS" if ok else "FAIL", note))
    say(f"STATUS {tool:<12} {'PASS' if ok else 'FAIL'}  {version}  {note}".rstrip())


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def download(url, dest, label, size_hint=""):
    """curl ships with macOS and with Windows 10 and 11, and it uses the system's certificates."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    say(f"Downloading {label}{' (' + size_hint + ')' if size_hint else ''} ...")
    curl = shutil.which("curl") or shutil.which("curl.exe")
    for attempt in range(3):
        if curl:
            r = subprocess.run([curl, "-fL", "--retry", "3", "-C", "-", "-sS", "-o", str(part), url])
            ok = r.returncode == 0
        else:
            try:
                import urllib.request
                urllib.request.urlretrieve(url, part)
                ok = True
            except Exception as e:  # noqa: BLE001
                say(f"  download error: {e}")
                ok = False
        if ok:
            part.replace(dest)
            return True
        time.sleep(3 * (attempt + 1))
    say(f"FAIL  Could not download {label} from {url}. Check the internet connection (a phone hotspot works) and run setup again.")
    return False


# ---------------------------------------------------------------- folders
def make_folders():
    for d in ("inbox", "projects", "finished", "done-raw"):
        (HOME / d).mkdir(parents=True, exist_ok=True)
    for d in (BIN, MODELS, FONTS):
        d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- ffmpeg
def ffmpeg_asset():
    sysname, mach = platform.system(), platform.machine().lower()
    if sysname == "Darwin":
        return "darwin-arm64" if mach in ("arm64", "aarch64") else "darwin-x64"
    if sysname == "Windows":
        return "win32-x64"   # runs on Windows ARM through emulation
    if sysname == "Linux":
        return "linux-arm64" if mach in ("arm64", "aarch64") else "linux-x64"
    return None


def ffmpeg_works(path):
    try:
        r = run([path, "-hide_banner", "-version"], timeout=30)
        return r.returncode == 0, (r.stdout.split("\n")[0].split(" ")[2] if r.returncode == 0 else "")
    except Exception:  # noqa: BLE001
        return False, ""


def setup_ffmpeg():
    """Always our own copy in .tools/bin, so every computer runs the same build."""
    asset = ffmpeg_asset()
    for name in ("ffmpeg", "ffprobe"):
        target = BIN / (name + EXE)
        if target.exists() and ffmpeg_works(target)[0]:
            continue
        if CHECK_ONLY:
            continue
        if not asset:
            continue
        gz = BIN / f"{name}.gz"
        url = f"https://github.com/eugeneware/ffmpeg-static/releases/download/{FFMPEG_TAG}/{name}-{asset}.gz"
        if not download(url, gz, name, "about 25 MB"):
            continue
        with gzip.open(gz, "rb") as src, open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)
        gz.unlink()
        if not WIN:
            target.chmod(0o755)
        if platform.system() == "Darwin":
            subprocess.run(["xattr", "-d", "com.apple.quarantine", str(target)], capture_output=True)
    paths = {}
    for name in ("ffmpeg", "ffprobe"):
        target = BIN / (name + EXE)
        ok, ver = ffmpeg_works(target) if target.exists() else (False, "")
        if not ok:  # last resort: one already on the computer (a homework install)
            found = shutil.which(name)
            if found:
                ok, ver = ffmpeg_works(found)
                if ok:
                    target = Path(found)
        paths[name] = str(target) if ok else ""
        status(name, ver or "-", ok, "" if ok else "not found; run setup again")
    return paths


# ---------------------------------------------------------------- python packages
def setup_venv():
    seg = True
    if not CHECK_ONLY:
        if not VPY.exists():
            say("Making the editing environment (Python 3.12) ...")
            r = run([UV, "venv", "--python", sys.executable, VENV])
            if r.returncode != 0:
                say(r.stderr)
        say("Installing the editing packages (about 300 MB, once) ...")
        r = run([UV, "pip", "install", "--python", VPY, *PACKAGES, MEDIAPIPE])
        if r.returncode != 0:
            say("  MediaPipe would not install on this computer. Captions will sit above the head instead of tucking behind it.")
            say("  " + r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "")
            r = run([UV, "pip", "install", "--python", VPY, *PACKAGES, OPENCV_FALLBACK])
            seg = False
            if r.returncode != 0:
                say(r.stderr)
    return seg


# ---------------------------------------------------------------- models and fonts
def setup_parakeet():
    folder = MODELS / PARAKEET
    if (folder / "tokens.txt").exists() or CHECK_ONLY:
        return folder
    tarball = MODELS / f"{PARAKEET}.tar.bz2"
    if not tarball.exists() and not download(PARAKEET_URL, tarball, "the Parakeet speech model", "about 480 MB, the big one"):
        return folder
    say("Unpacking the speech model ...")
    with tarfile.open(tarball, "r:bz2") as t:
        try:
            t.extractall(MODELS, filter="data")
        except TypeError:
            t.extractall(MODELS)
    tarball.unlink()
    return folder


def setup_fonts():
    want = {"Inter-Black.ttf", "Inter-Bold.ttf", "Inter-SemiBold.ttf"}
    if all((FONTS / f).exists() for f in want) or CHECK_ONLY:
        return
    z = FONTS / "inter.zip"
    if not download(INTER_URL, z, "the Inter font", "about 34 MB"):
        return
    with zipfile.ZipFile(z) as zf:
        for n in zf.namelist():
            base = n.rsplit("/", 1)[-1]
            if base in want and "/ttf/" in n:
                (FONTS / base).write_bytes(zf.read(n))
    z.unlink()


# ---------------------------------------------------------------- tests
TEST = r'''
import json, sys, time
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
out = {}
def rec(name, ok, ver, note=""):
    out[name] = [ok, ver, note]

try:
    import numpy, scipy
    rec("numpy", True, numpy.__version__ + " / scipy " + scipy.__version__)
except Exception as e:
    rec("numpy", False, "-", str(e)[:120])

try:
    import sherpa_onnx, wave
    import numpy as np
    m = Path(cfg["parakeet"])
    r = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(m / "encoder.int8.onnx"), decoder=str(m / "decoder.int8.onnx"),
        joiner=str(m / "joiner.int8.onnx"), tokens=str(m / "tokens.txt"),
        model_type="nemo_transducer", num_threads=2)
    wav = sorted((m / "test_wavs").glob("*.wav"))[0]
    with wave.open(str(wav)) as w:
        sr = w.getframerate(); a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    s = r.create_stream(); s.accept_waveform(sr, a); r.decode_stream(s)
    text = s.result.text.strip()
    ok = len(text.split()) >= 3 and len(s.result.timestamps) > 0
    rec("parakeet", ok, "sherpa-onnx " + sherpa_onnx.__version__, ("heard: " + text[:60]) if ok else "no words came back")
except Exception as e:
    rec("parakeet", False, "-", str(e)[:160])

try:
    from PIL import Image, ImageDraw, ImageFont, __version__ as pv
    f = ImageFont.truetype(str(Path(cfg["fonts"]) / "Inter-Black.ttf"), 120)
    im = Image.new("RGB", (600, 200)); ImageDraw.Draw(im).text((10, 10), "READY", font=f, fill="white")
    rec("pillow+inter", im.getbbox() is not None, pv)
except Exception as e:
    rec("pillow+inter", False, "-", str(e)[:120])

try:
    import cv2
    rec("opencv", True, cv2.__version__)
except Exception as e:
    rec("opencv", False, "-", str(e)[:120])

if cfg["segmentation"]:
    try:
        import mediapipe as mp, numpy as np
        frame = np.zeros((256, 256, 3), dtype=np.uint8)
        with mp.solutions.selfie_segmentation.SelfieSegmentation(model_selection=1) as seg:
            res = seg.process(frame)
        rec("mediapipe", res.segmentation_mask is not None, mp.__version__)
    except Exception as e:
        rec("mediapipe", False, "-", str(e)[:160])
print("RESULTS " + json.dumps(out))
'''


def run_tests(cfg_path, ff):
    # FFmpeg: make a real 2 second 9:16 clip with sound
    clip = TOOLS / "selftest.mp4"
    if ff.get("ffmpeg"):
        r = run([ff["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", clip])
        status("render", "h264+aac", r.returncode == 0 and clip.exists(), "" if r.returncode == 0 else r.stderr[-160:])
        clip.unlink(missing_ok=True)
    if not VPY.exists():
        status("python", "-", False, "the editing environment is missing; run setup again")
        return
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as t:
        t.write(TEST)
    r = run([VPY, t.name, cfg_path], timeout=600)
    os.unlink(t.name)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULTS ")), None)
    if not line:
        status("python", "-", False, (r.stderr or r.stdout)[-200:])
        return
    for name, (ok, ver, note) in json.loads(line[8:]).items():
        status(name, ver, ok, note)


def write_tools_md(cfg):
    lines = [
        "# Reels tools",
        "",
        f"Installed by the reels plugin setup, version {VERSION}. Run `/reels:setup` again to repair or update.",
        "",
        "| Tool | Version | Test | Note |",
        "| --- | --- | --- | --- |",
    ]
    lines += [f"| {t} | {v} | {s} | {n} |" for t, v, s, n in results]
    lines += [
        "",
        "## Where things live",
        "",
        f"- Python for editing: `{cfg['python']}`",
        f"- FFmpeg: `{cfg['ffmpeg']}`",
        f"- FFprobe: `{cfg['ffprobe']}`",
        f"- Speech model (NVIDIA Parakeet, CC BY 4.0): `{cfg['parakeet']}`",
        f"- Fonts (Inter, SIL Open Font License): `{cfg['fonts']}`",
        f"- Behind-head captions (MediaPipe): {'on' if cfg['segmentation'] else 'off on this computer, captions go above the head'}",
        "",
        "Drop raw videos in `inbox/`. Finished reels land in `finished/`.",
    ]
    (HOME / "TOOLS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    say(f"Reels setup {VERSION}: {platform.system()} {platform.machine()}, folder {HOME}")
    make_folders()
    ff = setup_ffmpeg()
    seg = setup_venv()
    parakeet = setup_parakeet()
    setup_fonts()
    cfg = {
        "version": VERSION,
        "home": str(HOME),
        "python": str(VPY),
        "ffmpeg": ff.get("ffmpeg", ""),
        "ffprobe": ff.get("ffprobe", ""),
        "parakeet": str(parakeet),
        "fonts": str(FONTS),
        "segmentation": seg,
        "os": platform.system(),
    }
    if CHECK_ONLY:
        old = TOOLS / "tools.json"
        if old.exists():
            cfg["segmentation"] = json.loads(old.read_text()).get("segmentation", seg)
    cfg_path = TOOLS / "tools.json"
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    run_tests(str(cfg_path), ff)
    if cfg["segmentation"] and any(t == "mediapipe" and s == "FAIL" for t, _, s, _ in results):
        cfg["segmentation"] = False
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        say("NOTE  MediaPipe did not pass its test. Captions will sit above the head on this computer.")
    write_tools_md(cfg)
    required = {"ffmpeg", "ffprobe", "render", "numpy", "parakeet", "pillow+inter", "opencv"}
    failed = [t for t, _, s, _ in results if s == "FAIL" and t in required]
    if failed:
        say("NOT READY  failed: " + ", ".join(failed) + ". Fix the lines above, then run setup again.")
        sys.exit(1)
    say(f"READY  Reels folder: {HOME}  (drop raw videos in {HOME / 'inbox'})")
    say("Credits: the Reels plugin by Kenny Jahng for The Builder Collective (https://www.thebuildercollective.ai). "
        "Speech recognition by NVIDIA Parakeet (CC BY 4.0) through sherpa-onnx; captions set in Inter.")


if __name__ == "__main__":
    main()
