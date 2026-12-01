"""Shared helpers for the reels engine. Pure Python plus FFmpeg, so the same code runs on Mac and Windows."""
import json
import os
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ.get("REELS_HOME") or (Path.home() / "Reels")).expanduser()
SKILL = Path(__file__).resolve().parent.parent
EFFECTS = SKILL / "effects"
TEMPLATES = SKILL / "templates"


def tools():
    p = HOME / ".tools" / "tools.json"
    if not p.exists():
        sys.exit("NOT SET UP  Run /reels:setup first (no tools.json in the Reels folder).")
    return json.loads(p.read_text(encoding="utf-8"))


def ffmpeg():
    return tools()["ffmpeg"] or "ffmpeg"


def ffprobe():
    return tools()["ffprobe"] or "ffprobe"


def run(cmd, check=True, quiet=True):
    cmd = [str(c) for c in cmd]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-12:])
        sys.exit(f"FAILED  {Path(cmd[0]).name} {' '.join(cmd[1:4])} ...\n{tail}")
    return r


def probe(path):
    """Duration, display size (after phone rotation), fps, and whether there is audio."""
    r = run([ffprobe(), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path])
    info = json.loads(r.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if not v:
        sys.exit(f"NO VIDEO  {path} has no video stream.")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    rot = int(v.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    if not (10 <= fps <= 120):
        fps = 30.0
    dur = float(info["format"].get("duration") or v.get("duration") or 0)
    return {"width": w, "height": h, "fps": fps, "duration": dur, "audio": a is not None}


def project_dir(name):
    p = Path(name)
    if not p.is_absolute() and not p.exists():
        p = HOME / "projects" / name
    if not p.exists():
        sys.exit(f"NO PROJECT  {p} does not exist.")
    return p


def load(p, default=None):
    p = Path(p)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def save(p, data):
    Path(p).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def open_file(path):
    """Open a file in the default app on Mac or Windows. Silent where there is no desktop."""
    path = str(path)
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", path])
        elif os.name == "nt":
            os.startfile(path)  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        pass


def fmt(t):
    """Seconds to m:ss.s"""
    t = max(0.0, float(t))
    return f"{int(t // 60)}:{t % 60:04.1f}"


def keep_segments(plan):
    return [(float(a), float(b)) for a, b in plan["keep"]]


def src_to_edit(t, keeps):
    """Map a time in the raw video to the edited video. None if that moment was cut."""
    off = 0.0
    for a, b in keeps:
        if a <= t <= b:
            return off + (t - a)
        off += b - a
    return None


def edit_to_src(t, keeps):
    off = 0.0
    for a, b in keeps:
        d = b - a
        if t <= off + d:
            return a + (t - off)
        off += d
    return keeps[-1][1] if keeps else t


def edited_words(words, keeps):
    """Words that survive the cut, with times on the edited timeline. A word must sit fully inside a keep."""
    out = []
    for w in words:
        for i, (a, b) in enumerate(keeps):
            if w["start"] >= a - 0.001 and w["end"] <= b + 0.001:
                s = src_to_edit(w["start"], keeps)
                e = src_to_edit(min(w["end"], b), keeps)
                out.append({**w, "start": round(s, 3), "end": round(e, 3), "seg": i})
                break
    return out


def caption_groups(words, max_words=2, max_chars=14, gap=0.35):
    """Split words into on-screen caption groups of one or two words, the way STYLE.md asks."""
    groups, cur = [], []
    for w in words:
        text = w["word"]
        if cur:
            joined = " ".join(x["word"] for x in cur + [w])
            pause = w["start"] - cur[-1]["end"]
            ends_sentence = cur[-1]["word"].rstrip()[-1:] in ".?!,"
            if len(cur) >= max_words or len(joined) > max_chars or pause > gap or ends_sentence:
                groups.append(cur)
                cur = []
        cur.append(w)
        if len(text) > max_chars:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups
