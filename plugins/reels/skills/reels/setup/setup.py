"""Reels setup, step two. Started by setup.sh (Mac) or setup.ps1 (Windows) with a Python 3.12 that uv fetched.

Puts everything in one folder (default ~/Reels, or $REELS_HOME):
  Reels/inbox, projects, finished, done-raw     the creator's folders
  Reels/.tools/{bin,venv,models,fonts}          the editing tools
  Reels/.tools/node                             Node.js and HyperFrames, for promo videos (skipped
                                                when the computer already has Node.js 22.19 or newer)
  Reels/.tools/tools.json                       where each tool lives (read by every other step)
  ~/.claude/skills/{hyperframes,...}            HeyGen's HyperFrames skills, from the same pinned release
  Reels/TOOLS.md                                the same, for people

Prints one STATUS line per tool, then READY when every required tool passed a real test.
Run again any time: it only fetches what is missing.
  python setup.py            install what is missing, then test
  python setup.py --check    test only, install nothing
"""
import gzip
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

VERSION = "0.3.1"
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
NODE_LTS = "v26.14.0"      # nodejs.org LTS build: macOS 13.5 or newer, Windows 10 or newer
NODE_OLD_MAC = "v22.23.5"  # for Macs on macOS 11 to 13.4
NODE_MIN = (22, 19, 0)     # HyperFrames needs Node.js 22.19 or newer
HYPERFRAMES = "0.10.6"     # pinned: the version the Mac, Windows and Linux tests passed with
NODE_DIR = TOOLS / "node"
HF_PREFIX = TOOLS / "npm"  # where HyperFrames goes when the computer already had its own Node.js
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


# ---------------------------------------------------------------- Node.js and HyperFrames (promo videos)
def rmtree(path):
    def fix(func, p, _exc):
        os.chmod(p, 0o700)
        func(p)
    if Path(path).exists():
        shutil.rmtree(path, onerror=fix)


def parse_version(text):
    nums = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in nums[:3]) if len(nums) >= 3 else None


def node_exe(folder):
    return folder / "node.exe" if WIN else folder / "bin" / "node"


def node_version(path):
    try:
        r = run([path, "--version"], timeout=30)
        return parse_version(r.stdout) if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def node_dist():
    sysname, mach = platform.system(), platform.machine().lower()
    arm = mach in ("arm64", "aarch64")
    if sysname == "Darwin":
        mac = parse_version(platform.mac_ver()[0] + ".0.0") or (0, 0, 0)
        ver = NODE_OLD_MAC if mac[:2] < (13, 5) else NODE_LTS
        return ver, f"node-{ver}-darwin-{'arm64' if arm else 'x64'}.tar.xz"
    if sysname == "Windows":
        return NODE_LTS, f"node-{NODE_LTS}-win-x64.zip"   # runs on Windows ARM through emulation
    if sysname == "Linux":
        return NODE_LTS, f"node-{NODE_LTS}-linux-{'arm64' if arm else 'x64'}.tar.xz"
    return None, None


def install_node():
    """The official build from nodejs.org, checked against its published checksum, unpacked into the Reels folder."""
    ver, name = node_dist()
    if not name:
        return False
    base = f"https://nodejs.org/dist/{ver}/"
    sums = TOOLS / "node-SHASUMS256.txt"
    if not download(base + "SHASUMS256.txt", sums, "the Node.js checksums"):
        return False
    want = next((l.split()[0] for l in sums.read_text().splitlines() if l.split()[-1:] == [name]), None)
    sums.unlink()
    archive = TOOLS / name
    if not download(base + name, archive, f"Node.js {ver}", "about 30 to 40 MB"):
        return False
    h = hashlib.sha256()
    with open(archive, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if not want or h.hexdigest() != want:
        archive.unlink()
        say("FAIL  The Node.js download did not match its checksum. Check the internet connection and run setup again.")
        return False
    say("Unpacking Node.js ...")
    tmp = TOOLS / "node-unpack"
    rmtree(tmp)
    tmp.mkdir(parents=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
    else:
        with tarfile.open(archive, "r:xz") as t:
            try:
                t.extractall(tmp, filter="data")
            except TypeError:
                t.extractall(tmp)
    archive.unlink()
    rmtree(NODE_DIR)
    (tmp / name.replace(".tar.xz", "").replace(".zip", "")).replace(NODE_DIR)
    rmtree(tmp)
    if platform.system() == "Darwin":
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(NODE_DIR)], capture_output=True)
    return True


def setup_node():
    """Use a Node.js 22.19+ that is already here (ours first, then the computer's). Otherwise fetch ours."""
    ours = node_exe(NODE_DIR)
    found = []
    if ours.exists():
        found.append((ours, True))
    # REELS_OWN_NODE=1 skips the computer's Node.js (the tests use it to check the path most attendees take)
    system = None if os.environ.get("REELS_OWN_NODE") == "1" else shutil.which("node")
    if system and not (ours.exists() and Path(system).resolve() == ours.resolve()):
        found.append((Path(system), False))
    for path, mine in found:
        v = node_version(path)
        if v and v >= NODE_MIN:
            status("node", "v" + ".".join(map(str, v)), True,
                   "in the Reels folder" if mine else f"already on this computer ({path})")
            return path, mine
    if not CHECK_ONLY and install_node():
        v = node_version(ours)
        if v and v >= NODE_MIN:
            status("node", "v" + ".".join(map(str, v)), True, "installed in the Reels folder")
            return ours, True
    status("node", "-", False, "Node.js 22.19 or newer is missing; run setup again")
    return None, False


def npm_cli(node):
    """npm's own script, run with the chosen node. Works the same on Mac, Windows and Linux."""
    node = Path(node)
    for c in (node.parent / "node_modules/npm/bin/npm-cli.js",                 # Windows layout
              node.resolve().parent.parent / "lib/node_modules/npm/bin/npm-cli.js"):  # Mac and Linux layout
        if c.exists():
            return [node, c]
    npm = shutil.which("npm", path=str(node.parent) + os.pathsep + os.environ.get("PATH", ""))
    return [npm] if npm else None


def hf_prefix(mine):
    return NODE_DIR if mine else HF_PREFIX


def hf_package(mine):
    return hf_prefix(mine) / ("node_modules" if WIN else "lib/node_modules") / "hyperframes"


def path_dirs(node, mine):
    """Folders new terminal and Claude sessions need on PATH: our Node (when we installed it), or HyperFrames' own."""
    if not node:
        return []
    return [Path(node).parent] if mine else [HF_PREFIX if WIN else HF_PREFIX / "bin"]


HF_TEST = """<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{margin:0;background:#111}
#stage{position:relative;width:540px;height:960px;background:#111;overflow:hidden}
#title{position:absolute;top:400px;width:100%;text-align:center;color:#fff;font:900 72px sans-serif;margin:0;animation:rise 1s ease-out both}
@keyframes rise{from{opacity:0;transform:translateY(60px)}to{opacity:1;transform:none}}
</style></head><body>
<div id="stage" data-composition-id="selftest" data-start="0" data-duration="1" data-width="540" data-height="960" data-fps="30">
  <h1 id="title" class="clip" data-start="0" data-duration="1" data-track-index="0">READY</h1>
</div>
</body></html>
"""


def setup_hyperframes(node, mine, ff):
    """HyperFrames renders HTML animation to MP4 (the promo video playbook). Pinned version, our FFmpeg."""
    info = {"hyperframes": "", "hyperframes_version": ""}
    if not node:
        status("hyperframes", "-", False, "needs Node.js first")
        return info
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join([str(Path(node).parent)] + [str(d) for d in path_dirs(node, mine)] + [env.get("PATH", "")])
    if ff.get("ffmpeg") and ff.get("ffprobe"):
        env["HYPERFRAMES_FFMPEG_PATH"] = ff["ffmpeg"]
        env["HYPERFRAMES_FFPROBE_PATH"] = ff["ffprobe"]
    pkg = hf_package(mine)

    def installed():
        try:
            return json.loads((pkg / "package.json").read_text())["version"]
        except Exception:  # noqa: BLE001
            return ""

    if mine and not CHECK_ONLY:
        # Our Node keeps its global packages in its own folder (Windows would use %APPDATA%\npm), so
        # `npx hyperframes` finds the pinned version. This file is read only by the Node in the Reels folder.
        npmrc = NODE_DIR / ("node_modules" if WIN else "lib/node_modules") / "npm" / "npmrc"
        if npmrc.parent.exists() and f"prefix={NODE_DIR}" not in (npmrc.read_text() if npmrc.exists() else ""):
            npmrc.write_text(f"prefix={NODE_DIR}\n", encoding="utf-8")
    if installed() != HYPERFRAMES and not CHECK_ONLY:
        npm = npm_cli(node)
        if npm:
            say(f"Installing HyperFrames {HYPERFRAMES} (the promo video renderer, about 70 MB, once) ...")
            cmd = npm + ["install", "-g", f"hyperframes@{HYPERFRAMES}", "--prefix", hf_prefix(mine),
                         "--no-fund", "--no-audit", "--loglevel=error"]
            r = run(cmd, env=env, timeout=1200)
            if r.returncode != 0:
                say("  " + (r.stderr.strip().splitlines() or ["npm install failed"])[-1])
    ver = installed()
    if not ver:
        status("hyperframes", "-", False, "did not install; run setup again")
        return info
    try:
        rel = json.loads((pkg / "package.json").read_text())["bin"]
        rel = rel if isinstance(rel, str) else rel.get("hyperframes") or next(iter(rel.values()))
    except Exception:  # noqa: BLE001
        rel = "dist/cli.js"
    cli = [node, pkg / rel]
    info.update(hyperframes=str(pkg / rel), hyperframes_version=ver)
    if not CHECK_ONLY:
        say("Fetching the Chrome that HyperFrames renders with (about 105 to 130 MB, once) ...")
        r = run(cli + ["browser", "ensure"], env=env, timeout=1200)
        if r.returncode != 0:
            say("  " + ((r.stderr or r.stdout).strip().splitlines() or ["browser download failed"])[-1])
    # Real test: render a 1 second 9:16 clip
    proj = TOOLS / "hyperframes-selftest"
    rmtree(proj)
    proj.mkdir(parents=True)
    (proj / "index.html").write_text(HF_TEST, encoding="utf-8")
    out = TOOLS / "hyperframes-selftest.mp4"
    out.unlink(missing_ok=True)
    try:
        r = run(cli + ["render", proj, "-o", out, "--quality", "draft", "--workers", "1", "--quiet"], env=env, timeout=900)
        ok = r.returncode == 0 and out.exists() and out.stat().st_size > 1000
        note = "" if ok else ((r.stderr or r.stdout).strip()[-160:] or "no video came out")
    except subprocess.TimeoutExpired:
        ok, note = False, "the test render took over 15 minutes"
    status("hyperframes", ver, ok, note)
    rmtree(proj)
    out.unlink(missing_ok=True)
    return info


HF_SKILLS_MARK = ".installed-by-reels"


def claude_skills_dir():
    base = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return (Path(base).expanduser() if base else Path.home() / ".claude") / "skills"


def setup_hf_skills(pkg, ver):
    """HeyGen's HyperFrames skills (Apache 2.0), copied from the pinned package so they match its CLI.
    They go in Claude's personal skills folder. A copy the person installed themselves is left alone."""
    src = Path(pkg) / "dist" / "skills"
    names = sorted(d.name for d in src.iterdir() if (d / "SKILL.md").exists()) if src.is_dir() else []
    if not names:
        status("hf skills", "-", False, "the HyperFrames package has no skills; run setup again")
        return [], False
    dest = claude_skills_dir()
    fresh, kept = False, []
    for n in names:
        d, mark = dest / n, dest / n / HF_SKILLS_MARK
        if d.exists() and not mark.exists():
            kept.append(n)
            continue
        if mark.exists() and mark.read_text(encoding="utf-8").strip() == ver and (d / "SKILL.md").exists():
            continue
        if CHECK_ONLY:
            continue
        try:
            rmtree(d)
            shutil.copytree(src / n, d)
            mark.write_text(ver + "\n", encoding="utf-8")
            fresh = True
        except Exception as e:  # noqa: BLE001
            say(f"  Could not copy the {n} skill: {e}")
    ok = all((dest / n / "SKILL.md").exists() for n in names)
    note = f"{', '.join(names)} in {dest}" + (f"; kept your own {', '.join(kept)}" if kept else "")
    status("hf skills", ver, ok, note if ok else "missing; run setup again")
    return [str(dest / n) for n in names], fresh


BLOCK_START = "# >>> reels plugin: Node.js and HyperFrames (added by /reels:setup) >>>"
BLOCK_END = "# <<< reels plugin <<<"


def shell_quote(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`") + '"'


def on_path(dirs):
    here = {os.path.normcase(os.path.normpath(p)) for p in os.environ.get("PATH", "").split(os.pathsep) if p}
    return all(os.path.normcase(os.path.normpath(str(d))) in here for d in dirs)


def windows_shadow_node():
    """Windows puts the all-users PATH before the user PATH. An older Node.js there hides ours in new sessions."""
    if not WIN:
        return None
    try:
        import winreg
        key = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            machine = winreg.QueryValueEx(k, "Path")[0]
    except Exception:  # noqa: BLE001
        return None
    for d in machine.split(";"):
        exe = Path(os.path.expandvars(d.strip())) / "node.exe" if d.strip() else None
        if exe and exe.exists():
            v = node_version(exe)
            return (exe, v) if v and v < NODE_MIN else None
    return None


def persist_env(dirs, ff, hf_ver=""):
    """So new terminal and Claude sessions can run node, npx and hyperframes. Returns what changed, for TOOLS.md."""
    values = {}
    if ff.get("ffmpeg") and ff.get("ffprobe"):
        values = {"HYPERFRAMES_FFMPEG_PATH": ff["ffmpeg"], "HYPERFRAMES_FFPROBE_PATH": ff["ffprobe"]}
    if hf_ver:
        values["HYPERFRAMES_STANDALONE_CLI_VERSION"] = hf_ver  # the HyperFrames skills run this exact release
    if CHECK_ONLY or not (dirs or values):
        return []
    changed = []
    if WIN:
        try:
            import ctypes
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
                try:
                    cur, kind = winreg.QueryValueEx(k, "Path")
                except FileNotFoundError:
                    cur, kind = "", winreg.REG_EXPAND_SZ
                parts = [p for p in cur.split(";") if p]
                norm = {os.path.normcase(p.rstrip("\\")) for p in parts}
                for d in reversed([str(d) for d in dirs]):
                    if os.path.normcase(d.rstrip("\\")) not in norm:
                        parts.insert(0, d)
                if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                    kind = winreg.REG_EXPAND_SZ
                winreg.SetValueEx(k, "Path", 0, kind, ";".join(parts))
                for name, val in values.items():
                    winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
            res = ctypes.c_ulong()
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 0x0002, 5000, ctypes.byref(res))
            changed.append("your Windows user environment (PATH" + (" and the HyperFrames settings)" if values else ")"))
        except Exception as e:  # noqa: BLE001
            say(f"  Could not update the Windows user PATH: {e}")
        return changed
    lines = [BLOCK_START]
    if dirs:
        lines.append("export PATH=" + shell_quote(os.pathsep.join(str(d) for d in dirs)) + ':"$PATH"')
    lines += [f"export {n}={shell_quote(v)}" for n, v in values.items()]
    lines.append(BLOCK_END)
    block = "\n".join(lines) + "\n"
    home = Path.home()
    if platform.system() == "Darwin":
        files = [home / ".zprofile", home / ".zshrc"] + [f for f in (home / ".bash_profile",) if f.exists()]
    else:
        files = [f for f in (home / ".profile", home / ".bash_profile", home / ".bashrc", home / ".zshrc") if f.exists()] or [home / ".profile"]
    pattern = re.compile(re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END) + r"\n?", re.S)
    for f in files:
        try:
            text = f.read_text(encoding="utf-8") if f.exists() else ""
            new = pattern.sub(lambda _m: block, text) if BLOCK_START in text else (text + ("\n" if text and not text.endswith("\n") else "") + block)
            if new != text:
                f.write_text(new, encoding="utf-8")
            changed.append(str(f))
        except Exception as e:  # noqa: BLE001
            say(f"  Could not update {f}: {e}")
    return changed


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
        f"- Node.js (for promo videos): `{cfg['node'] or 'missing'}`",
        f"- HyperFrames {cfg['hyperframes_version'] or ''} (promo video renderer, Apache 2.0): `{cfg['hyperframes'] or 'missing'}`",
        f"- HyperFrames skills by HeyGen (Apache 2.0): {', '.join(f'`{x}`' for x in cfg['hyperframes_skills']) or 'missing'}",
        f"- Added to PATH for new sessions in: {', '.join(cfg['path_changed']) if cfg['path_changed'] else 'nothing changed'}",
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
    node, node_mine = setup_node()
    hf = setup_hyperframes(node, node_mine, ff)
    hf_skills, skills_fresh = (setup_hf_skills(hf_package(node_mine), hf["hyperframes_version"])
                               if hf["hyperframes"] else ([], False))
    path_changed = persist_env(path_dirs(node, node_mine) if hf["hyperframes"] else [], ff, hf["hyperframes_version"])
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
        "node": str(node or ""),
        "node_path_dirs": [str(d) for d in path_dirs(node, node_mine)],
        "hyperframes": hf["hyperframes"],
        "hyperframes_version": hf["hyperframes_version"],
        "hyperframes_skills": hf_skills,
        "path_changed": path_changed,
    }
    if CHECK_ONLY:
        old = TOOLS / "tools.json"
        if old.exists():
            prev = json.loads(old.read_text())
            cfg["segmentation"] = prev.get("segmentation", seg)
            cfg["path_changed"] = prev.get("path_changed", [])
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
    if any(t in ("node", "hyperframes", "hf skills") and s == "FAIL" for t, _, s, _ in results):
        say("NOTE  HyperFrames is not ready, so promo videos cannot render yet. Reel editing works. Fix the node, hyperframes and hf skills lines above, then run setup again.")
    elif node_mine and windows_shadow_node():
        exe, v = windows_shadow_node()
        say(f"NOTE  An older Node.js (v{'.'.join(map(str, v))}, {exe.parent}) comes first for every account on this computer, "
            "so new sessions find it before the one in the Reels folder. Promo videos still render through the plugin. "
            "Update Node.js from nodejs.org so the HyperFrames skills can use npx.")
    elif skills_fresh or (path_changed and not on_path(path_dirs(node, node_mine))):
        # Only when the session that ran setup cannot see them yet (first run, or Claude not reopened)
        say("NOTE  Node.js, HyperFrames and the HyperFrames skills were added for new sessions. Quit and reopen Claude so it can find them.")
    say(f"READY  Reels folder: {HOME}  (drop raw videos in {HOME / 'inbox'})")
    say("Credits: the Reels plugin by Kenny Jahng for The Builder Collective (https://www.thebuildercollective.ai). "
        "Speech recognition by NVIDIA Parakeet (CC BY 4.0) through sherpa-onnx; captions set in Inter.")


if __name__ == "__main__":
    main()
