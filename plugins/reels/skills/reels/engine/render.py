"""Render the approved storyboard into a vertical reel.

  python render.py <project> --preview      540x960, fast, written to <project>/preview.mp4
  python render.py <project> --final        1080x1920, plus an upload copy under 50 MB, both in Reels/finished

Reads cutplan.json, edit_words.json, beats.json, and the Reels folder's style.json. Everything happens in one pass:
FFmpeg cuts and scales the raw video and pipes frames here; this script moves the camera, draws the captions,
tucks them behind the head (MediaPipe), and pipes the frames back to FFmpeg with the mixed sound.
"""
import argparse
import math
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (HOME, caption_groups, ffmpeg, fmt, keep_segments, load, open_file, probe,  # noqa: E402
                    project_dir, run, save, tools)

import cv2  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

AR = 48000


# ------------------------------------------------------------------ helpers
def hex_rgb(h, default=(123, 79, 214)):
    try:
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:  # noqa: BLE001
        return default


def ease_out(x):
    return 1 - (1 - x) ** 3


def beat_at(beats, t):
    for b in beats:
        if b["in"] - 1e-6 <= t < b["out"]:
            return b
    return beats[-1]


def music_on(beats, t):
    """music-drop takes the music out from that beat; music-returns (or the next beat) brings it back."""
    on = True
    for i, b in enumerate(beats):
        if b["in"] > t:
            break
        s = b.get("sound", "none")
        if s == "music-drop":
            nxt = beats[i + 1]["in"] if i + 1 < len(beats) else 1e9
            has_return = any(x.get("sound") == "music-returns" for x in beats[i + 1:])
            on = False if (has_return or t < nxt) else True
        elif s == "music-returns":
            on = True
    return on


# ------------------------------------------------------------------ sound
def synth_beat(dur, bpm, seed=7):
    """An original 4/4 beat built in code: kick, snare, hats, a bass line. Nothing sampled."""
    rng = np.random.default_rng(seed)
    n = int(dur * AR) + AR
    out = np.zeros(n, dtype=np.float32)
    spb = 60.0 / bpm
    t_k = np.arange(int(0.35 * AR)) / AR
    kick = (np.sin(2 * np.pi * (45 + 90 * np.exp(-t_k * 30)) * t_k) * np.exp(-t_k * 9)).astype(np.float32)
    t_s = np.arange(int(0.22 * AR)) / AR
    snare = (rng.standard_normal(len(t_s)) * np.exp(-t_s * 18) * 0.6 + np.sin(2 * np.pi * 190 * t_s) * np.exp(-t_s * 25) * 0.5).astype(np.float32)
    t_h = np.arange(int(0.05 * AR)) / AR
    hat = (np.diff(rng.standard_normal(len(t_h) + 1)) * np.exp(-t_h * 90) * 0.25).astype(np.float32)
    roots = [55.0, 55.0, 43.65, 49.0]   # A, A, F, G
    beat_i = 0
    t = 0.0
    while t < dur + spb:
        i = int(t * AR)
        pos = beat_i % 4
        if pos in (0, 2):
            out[i:i + len(kick)] += kick[: max(0, n - i)][: len(out[i:i + len(kick)])]
        if pos in (1, 3):
            seg = out[i:i + len(snare)]
            seg += snare[: len(seg)]
        for half in (0, 0.5):
            j = int((t + half * spb) * AR)
            seg = out[j:j + len(hat)]
            seg += hat[: len(seg)]
        f = roots[(beat_i // 4) % 4]
        tb = np.arange(int(spb * 0.9 * AR)) / AR
        bass = (np.sign(np.sin(2 * np.pi * f * tb)) * 0.12 * np.exp(-tb * 3)).astype(np.float32)
        seg = out[i:i + len(bass)]
        seg += bass[: len(seg)]
        beat_i += 1
        t += spb
    out = np.tanh(out * 1.2) * 0.5
    return out[: int(dur * AR)]


def sfx(kind, seed=3):
    rng = np.random.default_rng(seed)
    if kind == "whoosh":
        d = 0.45
        t = np.arange(int(d * AR)) / AR
        noise = rng.standard_normal(len(t)).astype(np.float32)
        env = np.sin(np.pi * t / d) ** 2
        # sweep a simple one-pole lowpass upward
        y = np.zeros_like(noise)
        acc = 0.0
        for i, x in enumerate(noise):
            a = 0.02 + 0.5 * (i / len(noise))
            acc += a * (x - acc)
            y[i] = acc
        return (y * env * 0.9).astype(np.float32), d / 2   # peak in the middle
    if kind == "hit":
        d = 0.6
        t = np.arange(int(d * AR)) / AR
        boom = np.sin(2 * np.pi * (40 + 60 * np.exp(-t * 20)) * t) * np.exp(-t * 6)
        click = rng.standard_normal(len(t)) * np.exp(-t * 80) * 0.4
        return ((boom + click) * 0.9).astype(np.float32), 0.0
    return None, 0.0


def read_wav(path):
    with wave.open(str(path)) as w:
        ch = w.getnchannels()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return a.reshape(-1, ch).mean(axis=1) if ch > 1 else a


def write_wav(path, a):
    a = np.clip(a, -1, 1)
    st = np.stack([a, a], axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(AR)
        w.writeframes((st * 32767).astype(np.int16).tobytes())


def build_audio(proj, plan, keeps, words, beats, style, dur):
    work = proj / "work"
    parts, labels = [], []
    for i, (a, b) in enumerate(keeps):
        d = b - a
        parts.append(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d=0.012,afade=t=out:st={max(0.0, d - 0.018):.3f}:d=0.018[a{i}]")
        labels.append(f"[a{i}]")
    graph = ";".join(parts) + ";" + "".join(labels) + f"concat=n={len(keeps)}:v=0:a=1,aresample={AR}[out]"
    run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", plan["source"], "-filter_complex", graph,
         "-map", "[out]", "-ac", "1", "-c:a", "pcm_s16le", work / "voice.wav"])
    voice = read_wav(work / "voice.wav")
    n = int(dur * AR)
    voice = np.pad(voice, (0, max(0, n - len(voice))))[:n]

    music = synth_beat(dur, int(style.get("bpm", 124)))
    music = np.pad(music, (0, max(0, n - len(music))))[:n]
    # duck under the voice: speaking windows from the words
    speak = np.zeros(n, dtype=np.float32)
    for w in words:
        s, e = int(max(0, w["start"] - 0.12) * AR), int(min(dur, w["end"] + 0.15) * AR)
        speak[s:e] = 1
    k = int(0.08 * AR)
    speak = np.convolve(speak, np.ones(k) / k, mode="same")
    gain = 0.32 - 0.22 * speak
    on = np.array([1.0 if music_on(beats, i / 20) else 0.0 for i in range(int(dur * 20) + 1)], dtype=np.float32)
    on = np.repeat(on, AR // 20)[:n]
    on = np.pad(on, (0, max(0, n - len(on))), constant_values=1.0)
    on = np.convolve(on, np.ones(int(0.03 * AR)) / int(0.03 * AR), mode="same")
    mix = voice + music * gain * on * float(style.get("music_level", 1.0))

    for b in beats:
        kind = b.get("sound", "none")
        if kind not in ("whoosh", "hit"):
            continue
        clip, peak = sfx(kind, seed=b["n"])
        at = int((b["in"] - peak) * AR)
        s0 = max(0, at)
        seg = mix[s0:s0 + len(clip) - (s0 - at)]
        seg += clip[s0 - at: s0 - at + len(seg)] * 0.35
    write_wav(work / "mix_raw.wav", mix * 0.9)

    # two-pass loudness to about -14 LUFS for social video
    r = run([ffmpeg(), "-hide_banner", "-i", work / "mix_raw.wav", "-af",
             "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], check=False)
    import json as _json
    txt = r.stderr
    js = _json.loads(txt[txt.rfind("{"): txt.rfind("}") + 1])
    af = (f"loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={js['input_i']}:measured_TP={js['input_tp']}:"
          f"measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:offset={js['target_offset']}:linear=true")
    run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", work / "mix_raw.wav", "-af", af,
         "-ar", AR, "-c:a", "pcm_s16le", work / "mix.wav"])
    return work / "mix.wav"


# ------------------------------------------------------------------ captions
class Captions:
    def __init__(self, words, beats, style, W, H, fonts):
        self.W, self.H = W, H
        self.brand = hex_rgb(style.get("brand", "#7B4FD6"))
        self.text = hex_rgb(style.get("text", "#FFFFFF"), (255, 255, 255))
        self.stroke = hex_rgb(style.get("stroke", "#000000"), (0, 0, 0))
        font = style.get("font")
        self.font_path = font if font and Path(font).exists() else str(Path(fonts) / "Inter-Black.ttf")
        self.cache, self.fonts = {}, {}
        self.groups = []   # (start, end, words, beat)
        for b in beats:
            bw = [w for w in words if b["in"] - 0.01 <= (w["start"] + w["end"]) / 2 < b["out"] + 0.01]
            emph = {e.upper().strip(".,!?") for e in b.get("emphasis", [])}
            for g in caption_groups(bw):
                gw = [{"text": w["word"].upper().strip(".,!?;:"), "start": w["start"], "end": w["end"],
                       "emph": w["word"].upper().strip(".,!?;:") in emph} for w in g]
                self.groups.append({"start": g[0]["start"], "end": g[-1]["end"], "words": gw, "beat": b})
        for i, g in enumerate(self.groups):
            nxt = self.groups[i + 1]["start"] if i + 1 < len(self.groups) else g["end"] + 0.6
            g["until"] = min(nxt, g["end"] + 0.6)
            g["from"] = g["start"] - 0.04

    def font(self, size):
        if size not in self.fonts:
            self.fonts[size] = ImageFont.truetype(self.font_path, size)
        return self.fonts[size]

    def at(self, t):
        for i, g in enumerate(self.groups):
            if g["from"] <= t < g["until"]:
                return i, g
        return None, None

    def image(self, gi, g, t):
        active = max([i for i, w in enumerate(g["words"]) if w["start"] <= t + 0.02] or [0])
        age = t - g["from"]
        pop = 2 if age > 0.1 else (1 if age > 0.05 else 0)
        key = (gi, active, pop)
        if key in self.cache:
            return self.cache[key]
        W = self.W
        base = int(W * 0.16)              # one or two words, as big as the frame allows
        text = " ".join(w["text"] for w in g["words"])
        size = base
        while size > int(W * 0.06):       # long words shrink to fit the width
            f = self.font(size)
            if f.getlength(text) + size * 0.2 <= W * 0.88:
                break
            size -= 4
        size = int(size * (0.86, 0.94, 1.0)[pop])
        f = self.font(size)
        sw = max(2, int(size * 0.09))
        asc, desc = f.getmetrics()
        tw = int(f.getlength(text)) + 2 * sw + 4
        th = asc + desc + 2 * sw
        im = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        x = sw + 2
        for i, w in enumerate(g["words"]):
            col = self.brand if (i == active or w["emph"]) else self.text
            d.text((x, sw), w["text"], font=f, fill=col + (255,), stroke_width=sw, stroke_fill=self.stroke + (255,))
            x += int(f.getlength(w["text"] + " "))
        arr = np.array(im)
        # trim to the ink
        ys, xs = np.where(arr[:, :, 3] > 0)
        if len(ys):
            arr = arr[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
        self.cache[key] = arr
        return arr


# ------------------------------------------------------------------ camera
def camera(t, beat, prev_beat, next_beat, fps, W, H):
    """Scale, shift x, shift y, blur kind, blur amount, flash (0..1) for this moment."""
    scale = 1.15 if beat.get("zoom") else 1.0
    dx = dy = 0.0
    blur, blur_amt, flash = None, 0.0, 0.0
    since = t - beat["in"]
    until_next = (next_beat["in"] - t) if next_beat else 1e9
    f_since, f_until = since * fps, until_next * fps
    tr = beat.get("transition", "none")
    ntr = next_beat.get("transition", "none") if next_beat else "none"
    if tr == "punch-in" and f_since < 6:
        scale *= 1 + 0.06 * (1 - ease_out(f_since / 6))
    if tr == "zoom-blur" and f_since < 8:
        k = 1 - ease_out(f_since / 8)
        scale *= 1 + 0.35 * k
        blur, blur_amt = "zoom", k
    if ntr == "zoom-blur" and f_until < 4:
        k = 1 - f_until / 4
        scale *= 1 + 0.25 * k
        blur, blur_amt = "zoom", k * 0.7
    if tr == "whip-pan" and f_since < 6:
        k = 1 - ease_out(f_since / 6)
        dx += W * 0.6 * k
        blur, blur_amt = "h", k
    if ntr == "whip-pan" and f_until < 4:
        k = 1 - f_until / 4
        dx -= W * 0.6 * k
        blur, blur_amt = "h", k
    if ntr == "white-flash" and f_until <= 2:
        flash = max(flash, (0.55, 1.0, 0.9)[int(max(0, min(2, 2 - f_until)))])
    if tr == "white-flash" and f_since < 4:
        flash = max(flash, (0.85, 0.5, 0.25, 0.1)[int(f_since)])
    if tr == "screen-shake" and f_since < 9:
        k = 1 - f_since / 9
        amp = 18 * W / 1080 * k
        dx += amp * math.sin(f_since * 2.7)
        dy += amp * math.cos(f_since * 3.9)
        scale *= 1.04
    return scale, dx, dy, blur, blur_amt, flash


def apply_camera(frame, cam, W, H):
    scale, dx, dy, blur, amt, flash = cam
    if scale != 1.0 or dx or dy:
        cx, cy = W / 2, H * 0.42
        M = np.float32([[scale, 0, cx - scale * cx + dx], [0, scale, cy - scale * cy + dy]])
        frame = cv2.warpAffine(frame, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    if blur == "h" and amt > 0.05:
        k = max(3, int(W * 0.12 * amt) | 1)
        frame = cv2.blur(frame, (k, 1))
    if blur == "zoom" and amt > 0.05:
        acc = frame.astype(np.float32)
        steps = 5
        for s in range(1, steps):
            z = 1 + 0.035 * s * amt
            M = np.float32([[z, 0, W / 2 - z * W / 2], [0, z, H * 0.42 - z * H * 0.42]])
            acc += cv2.warpAffine(frame, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        frame = (acc / steps).astype(np.uint8)
    if flash > 0:
        frame = cv2.addWeighted(frame, 1 - flash, np.full_like(frame, 255), flash, 0)
    return frame


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--preview", action="store_true")
    g.add_argument("--final", action="store_true")
    ap.add_argument("--name", help="file name for the finished reel (default: the storyboard title)")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    proj = project_dir(args.project)
    plan, beats_doc, words = load(proj / "cutplan.json"), load(proj / "beats.json"), load(proj / "edit_words.json")
    if not (plan and beats_doc and words is not None):
        sys.exit("MISSING  cutplan.json, beats.json or edit_words.json")
    state = load(proj / "state.json", {}) or {}
    if not state.get("approved"):
        sys.exit("NOT APPROVED  The storyboard has not been approved. Show the storyboard and wait for APPROVED, "
                 "then run approve.py.")
    style = load(HOME / "style.json", {}) or {}
    tl = tools()
    keeps = keep_segments(plan)
    beats = sorted(beats_doc["beats"], key=lambda b: b["in"])
    src = probe(plan["source"])
    W, H = (540, 960) if args.preview else (1080, 1920)
    fps = round(src["fps"]) if abs(src["fps"] - round(src["fps"])) < 0.05 else 30
    fps = min(fps, 60)
    dur = sum(b - a for a, b in keeps)
    nframes = int(round(dur * fps))
    work = proj / "work"
    work.mkdir(exist_ok=True)
    t0 = time.time()

    print(f"Sound: cutting the voice, building the beat, setting loudness ...", flush=True)
    mix = build_audio(proj, plan, keeps, words, beats, style, dur)

    seg_on = bool(tl.get("segmentation")) and any(b.get("placement") == "behind" for b in beats)
    segmenter = None
    if tl.get("segmentation"):
        try:
            import mediapipe as mp
            segmenter = mp.solutions.selfie_segmentation.SelfieSegmentation(model_selection=1)
        except Exception as e:  # noqa: BLE001
            print(f"NOTE  MediaPipe would not start ({e}). Captions go above the head.")
            seg_on = False

    # FFmpeg: cut, rotate, fill 9:16, constant frame rate, raw frames out
    vparts, vlabels = [], []
    for i, (a, b) in enumerate(keeps):
        vparts.append(f"[0:v]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS[v{i}]")
        vlabels.append(f"[v{i}]")
    graph = (";".join(vparts) + ";" + "".join(vlabels) + f"concat=n={len(keeps)}:v=1:a=0,"
             f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={fps},format=rgb24[v]")
    dec = subprocess.Popen([tl["ffmpeg"], "-hide_banner", "-loglevel", "error", "-i", plan["source"],
                            "-filter_complex", graph, "-map", "[v]", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           stdout=subprocess.PIPE)
    if args.preview:
        out = proj / "preview.mp4"
        venc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26"]
    else:
        title = args.name or beats_doc.get("title") or proj.name
        safe = "".join(c for c in title if c not in '<>:"/\\|?*').strip() or proj.name
        out = HOME / "finished" / f"{safe} final.mp4"
        venc = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high"]
    tmp_out = work / ("preview_tmp.mp4" if args.preview else "final_tmp.mp4")
    enc = subprocess.Popen([tl["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                            "-i", str(mix), *venc, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                            "-movflags", "+faststart", "-shortest", str(tmp_out)], stdin=subprocess.PIPE)

    caps = Captions(words, beats, style, W, H, tl["fonts"])
    head_top = H * 0.30
    fsize = W * H * 3
    i = 0
    last_report = 0
    while True:
        buf = dec.stdout.read(fsize)
        if len(buf) < fsize:
            break
        t = i / fps
        frame = np.frombuffer(buf, dtype=np.uint8).reshape(H, W, 3)
        bi = next((k for k, b in enumerate(beats) if b["in"] - 1e-6 <= t < b["out"]), len(beats) - 1)
        beat = beats[bi]
        cam = camera(t, beat, beats[bi - 1] if bi else None, beats[bi + 1] if bi + 1 < len(beats) else None, fps, W, H)
        frame = apply_camera(frame, cam, W, H)
        mask = None
        if segmenter is not None:
            small = cv2.resize(frame, (256, int(256 * H / W)))
            res = segmenter.process(small)
            if res.segmentation_mask is not None:
                m = res.segmentation_mask
                cols = m[:, int(m.shape[1] * 0.2): int(m.shape[1] * 0.8)] > 0.5
                rows = np.where(cols.sum(axis=1) > cols.shape[1] * 0.04)[0]
                if len(rows):
                    top = rows[0] / m.shape[0] * H
                    head_top += (top - head_top) * 0.25        # smooth so captions do not jitter
                if seg_on and beat.get("placement") == "behind":
                    mask = cv2.resize(m, (W, H))
        gi, grp = caps.at(t)
        if grp is not None:
            img = caps.image(gi, grp, t)
            ch, cw = img.shape[:2]
            behind = mask is not None and grp["beat"].get("placement") == "behind"
            bottom = head_top + 0.22 * ch if behind else head_top - 0.025 * H
            y0 = int(max(H * 0.07, min(bottom - ch, H * 0.62)))
            x0 = int((W - cw) / 2)
            y1, x1 = min(H, y0 + ch), min(W, x0 + cw)
            img = img[: y1 - y0, : x1 - x0]
            region = frame[y0:y1, x0:x1].astype(np.float32)
            a = img[:, :, 3:4].astype(np.float32) / 255
            if behind:
                a = a * (1 - np.clip((mask[y0:y1, x0:x1, None] - 0.35) / 0.3, 0, 1))
            frame = frame.copy()
            frame[y0:y1, x0:x1] = (region * (1 - a) + img[:, :, :3].astype(np.float32) * a).astype(np.uint8)
        enc.stdin.write(frame.tobytes())
        i += 1
        if time.time() - last_report > 10:
            last_report = time.time()
            print(f"  frame {i} of {nframes} ({100 * i // max(1, nframes)}%)", flush=True)
    dec.wait()
    enc.stdin.close()
    enc.wait()
    if enc.returncode != 0 or not tmp_out.exists():
        sys.exit("FAILED  The encoder stopped. Run again; if it fails twice, read the error above.")
    try:
        tmp_out.replace(out)
    except PermissionError:
        sys.exit(f"FAILED  {out.name} is open in another app (a video player?). Close it and run again.")
    took = time.time() - t0
    size = out.stat().st_size / 1e6

    # QA: loudness and length
    r = run([tl["ffmpeg"], "-hide_banner", "-i", out, "-af", "ebur128", "-f", "null", "-"], check=False)
    lufs = next((l.split("I:")[1].strip() for l in r.stderr.splitlines()[::-1] if " I:" in l and "LUFS" in l), "?")
    o = probe(out)
    print(f"DONE  {out}")
    print(f"      {o['width']}x{o['height']}, {fmt(o['duration'])}, {size:.1f} MB, loudness {lufs}, rendered in {took:.0f} s")
    upload = None
    if not args.preview and size > 45:
        # Instagram and most schedulers take files under 50 MB more reliably
        upload = out.with_name(out.stem.replace(" final", "") + " upload.mp4")
        kbps = int(40 * 8000 / max(1.0, o["duration"])) - 192
        run([tl["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error", "-i", out, "-c:v", "libx264", "-preset", "medium",
             "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.3)}k", "-bufsize", f"{kbps * 2}k", "-pix_fmt", "yuv420p",
             "-c:a", "copy", "-movflags", "+faststart", upload])
        print(f"UPLOAD COPY  {upload}  ({upload.stat().st_size / 1e6:.1f} MB, for posting)")
    state = load(proj / "state.json", {}) or {}
    state["preview" if args.preview else "final"] = str(out)
    if upload:
        state["upload"] = str(upload)
    save(proj / "state.json", state)
    if not args.no_open:
        open_file(out)


if __name__ == "__main__":
    main()
