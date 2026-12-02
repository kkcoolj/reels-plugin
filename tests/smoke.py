"""End-to-end smoke test: a talking clip made from the speech model's sample, through every engine step.

  <tools python> tests/smoke.py        (run after setup; uses REELS_HOME)
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1] / "plugins" / "reels" / "skills" / "reels" / "engine"
HOME = Path(os.environ.get("REELS_HOME") or Path.home() / "Reels")
tools = json.loads((HOME / ".tools" / "tools.json").read_text())
PY, FF = sys.executable, tools["ffmpeg"]
wav = Path(tools["parakeet"]) / "test_wavs" / "0.wav"
proj = HOME / "projects" / "smoke"
proj.mkdir(parents=True, exist_ok=True)
clip = HOME / "inbox" / "smoke.mp4"


def step(*args, env=None):
    print("::", " ".join(str(a) for a in args), flush=True)
    r = subprocess.run([str(a) for a in args], env=env)
    if r.returncode:
        sys.exit(f"SMOKE FAIL at {args[1] if len(args) > 1 else args[0]}")


step(FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30",
     "-i", wav, "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", clip)
step(PY, ENGINE / "transcribe.py", clip, proj)
words = json.loads((proj / "words.json").read_text())
assert len(words) > 5, "too few words"
step(PY, ENGINE / "autocut.py", proj)
step(PY, ENGINE / "cutcheck.py", proj)
plan = json.loads((proj / "cutplan.json").read_text())
L = sum(b - a for a, b in plan["keep"])
(proj / "beats.json").write_text(json.dumps({"title": "Smoke test", "version": 1, "beats": [
    {"n": 1, "role": "hook", "in": 0, "out": L / 2, "transition": "none", "placement": "behind", "sound": "none",
     "emphasis": [words[1]["word"]], "why": "test"},
    {"n": 2, "role": "key", "in": L / 2, "out": L, "transition": "white-flash", "placement": "above", "zoom": True,
     "sound": "hit", "why": "test"}]}))
step(PY, ENGINE / "storyboard.py", proj, "--no-open")
step(PY, ENGINE / "approve.py", proj)
step(PY, ENGINE / "render.py", proj, "--preview", "--no-open")
assert (proj / "preview.mp4").stat().st_size > 50_000

# Every move and every look in the catalog, one beat each, in one more preview render
cat = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ENGINE.parent / "effects").glob("*/effect.json"))]
moves = [e["id"] for e in cat if e["kind"] == "move"]
looks = [e["id"] for e in cat if e["kind"] == "look"]
assert len(moves) == 14 and len(looks) == 3, (moves, looks)
n = len(moves)
beats = []
for i, mv in enumerate(moves):
    beats.append({"n": i + 1, "role": "point", "in": L * i / n, "out": L * (i + 1) / n, "transition": mv,
                  "look": looks[i % len(looks)] if i < 2 * len(looks) else "none",
                  "placement": "behind" if i % 4 == 1 else "above", "zoom": i % 5 == 4,
                  "sound": ["none", "whoosh", "hit"][i % 3], "why": "test"})
(proj / "beats.json").write_text(json.dumps({"title": "Smoke test all effects", "version": 2, "beats": beats}))
print(":: storyboard with every effect", flush=True)
r = subprocess.run([str(PY), str(ENGINE / "storyboard.py"), str(proj), "--no-open"], capture_output=True, text=True)
print(r.stdout[-1500:], r.stderr[-1500:])
if r.returncode or "PROBLEM" in r.stdout:
    sys.exit("SMOKE FAIL at storyboard with every effect")
step(PY, ENGINE / "approve.py", proj)
(proj / "preview.mp4").unlink()
step(PY, ENGINE / "render.py", proj, "--preview", "--no-open")
assert (proj / "preview.mp4").stat().st_size > 50_000

# HyperFrames (promo videos): the pinned version, then a 2 second 9:16 render with the smoke clip and a title
pin = re.search(r'^HYPERFRAMES = "([^"]+)"', (ENGINE.parent / "setup" / "setup.py").read_text(encoding="utf-8"), re.M)[1]
NODE, HF = tools.get("node"), tools.get("hyperframes")
assert NODE and HF, "setup did not record Node.js and HyperFrames in tools.json"
env = dict(os.environ, HYPERFRAMES_FFMPEG_PATH=FF, HYPERFRAMES_FFPROBE_PATH=tools["ffprobe"], HYPERFRAMES_NO_TELEMETRY="1")
ver = subprocess.run([NODE, HF, "--version"], capture_output=True, text=True, env=env).stdout.strip()
assert ver == pin, f"HyperFrames {ver!r}, expected {pin}"
hfp = proj / "hyperframes"
hfp.mkdir(exist_ok=True)
shutil.copy(clip, hfp / "clip.mp4")
(hfp / "index.html").write_text("""<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{margin:0;background:#000}
#stage{position:relative;width:1080px;height:1920px;overflow:hidden;background:#000}
#clip{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
#title{position:absolute;top:760px;width:100%;text-align:center;color:#fff;font:900 120px sans-serif;margin:0;animation:rise .8s ease-out both}
@keyframes rise{from{opacity:0;transform:translateY(80px)}to{opacity:1;transform:none}}
</style></head><body>
<div id="stage" data-composition-id="smoke" data-start="0" data-duration="2" data-width="1080" data-height="1920" data-fps="30">
  <video id="clip" class="clip" src="clip.mp4" data-start="0" data-duration="2" data-track-index="0" data-has-audio="true" playsinline></video>
  <h1 id="title" class="clip" data-start="0" data-duration="2" data-track-index="1">SMOKE OK</h1>
</div>
</body></html>
""", encoding="utf-8")
promo = proj / "promo.mp4"
promo.unlink(missing_ok=True)
step(NODE, HF, "render", hfp, "-o", promo, "--quality", "draft", "--workers", "1", "--quiet", env=env)
probe = json.loads(subprocess.run([tools["ffprobe"], "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                                   "-of", "json", promo], capture_output=True, text=True).stdout)
kinds = [s["codec_type"] for s in probe["streams"]]
size = [(s["width"], s["height"]) for s in probe["streams"] if s["codec_type"] == "video"]
print(":: promo.mp4", probe["format"]["duration"], "s", kinds, size, flush=True)
assert 1.8 < float(probe["format"]["duration"]) < 2.3 and "audio" in kinds and size == [(1080, 1920)], probe
print("SMOKE OK", flush=True)
