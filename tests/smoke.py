"""End-to-end smoke test: a talking clip made from the speech model's sample, through every engine step.

  <tools python> tests/smoke.py        (run after setup; uses REELS_HOME)
"""
import json
import os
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


def step(*args):
    print("::", " ".join(str(a) for a in args), flush=True)
    r = subprocess.run([str(a) for a in args])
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
print("SMOKE OK", flush=True)
