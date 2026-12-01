"""Render the approved storyboard into a vertical reel.

  python render.py <project> --preview      540x960, fast, written to <project>/preview.mp4
  python render.py <project> --final        1080x1920, plus an upload copy under 50 MB, both in Reels/finished

Reads cutplan.json, edit_words.json, beats.json, and the Reels folder's style.json. Everything happens in one pass:
FFmpeg cuts and scales the raw video and pipes frames here; this script moves the camera, plays the transitions,
grades the looks, draws the captions, tucks them behind the head (MediaPipe), and pipes the frames back to FFmpeg
with the mixed sound.

Effect timing is counted in frames at 30 fps, so a move lasts the same time in a 30 or 60 fps video.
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
TB = 30.0           # effect frames are counted at 30 fps
# Transitions that show the last picture of the outgoing beat while the new one comes in, and their length in frames
HELD = {"push": 8, "drop": 6, "reveal": 9, "iris": 10, "blinds": 10, "barn-doors": 9, "clock-wipe": 12}
DROP_BOUNCE = 9     # frames of settle after the drop lands
SFX_DELAY = {"drop": HELD["drop"] / TB}   # the hit plays when the shot lands


# ------------------------------------------------------------------ helpers
def hex_rgb(h, default=(123, 79, 214)):
    try:
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:  # noqa: BLE001
        return default


def ease_out(x):
    return 1 - (1 - x) ** 3


def ease_in_out(x):
    x = min(1.0, max(0.0, x))
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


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
        at = int((b["in"] + SFX_DELAY.get(b.get("transition"), 0.0) - peak) * AR)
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
    """How the camera sits at this moment: scale, shift, turn, blur and flash."""
    cam = {"scale": 1.15 if beat.get("zoom") else 1.0, "dx": 0.0, "dy": 0.0, "rot": 0.0,
           "blur": None, "amt": 0.0, "flash": 0.0}
    since = t - beat["in"]
    until_next = (next_beat["in"] - t) if next_beat else 1e9
    f_since, f_until = since * TB, until_next * TB
    tr = beat.get("transition", "none")
    ntr = next_beat.get("transition", "none") if next_beat else "none"
    look = beat.get("look", "none")
    px = W / 1080
    if tr == "punch-in" and f_since < 6:
        cam["scale"] *= 1 + 0.06 * (1 - ease_out(f_since / 6))
    if tr == "zoom-blur" and f_since < 8:
        k = 1 - ease_out(f_since / 8)
        cam["scale"] *= 1 + 0.35 * k
        cam["blur"], cam["amt"] = "zoom", k
    if ntr == "zoom-blur" and f_until < 4:
        k = 1 - f_until / 4
        cam["scale"] *= 1 + 0.25 * k
        cam["blur"], cam["amt"] = "zoom", k * 0.7
    if tr == "whip-pan" and f_since < 6:
        k = 1 - ease_out(f_since / 6)
        cam["dx"] += W * 0.6 * k
        cam["blur"], cam["amt"] = "h", k
    if ntr == "whip-pan" and f_until < 4:
        k = 1 - f_until / 4
        cam["dx"] -= W * 0.6 * k
        cam["blur"], cam["amt"] = "h", k
    if ntr == "white-flash" and f_until <= 2:
        cam["flash"] = max(cam["flash"], (0.55, 1.0, 0.9)[int(max(0, min(2, 2 - f_until)))])
    if tr == "white-flash" and f_since < 4:
        cam["flash"] = max(cam["flash"], (0.85, 0.5, 0.25, 0.1)[int(f_since)])
    if tr == "screen-shake" and f_since < 9:
        k = 1 - f_since / 9
        amp = 18 * px * k
        cam["dx"] += amp * math.sin(f_since * 2.7)
        cam["dy"] += amp * math.cos(f_since * 3.9)
        cam["scale"] *= 1.04
    if tr == "spin" and f_since < 8:                 # the new shot turns in from 30 degrees
        k = 1 - ease_out(f_since / 8)
        cam["rot"] += 30 * k
        cam["scale"] *= 1 + 0.3 * k
        cam["blur"], cam["amt"] = "spin", k
    if ntr == "spin" and f_until < 4:                # the old shot starts the turn
        k = 1 - f_until / 4
        cam["rot"] -= 12 * k
        cam["scale"] *= 1 + 0.12 * k
        cam["blur"], cam["amt"] = "spin", k * 0.6
    if tr == "drop" and HELD["drop"] <= f_since < HELD["drop"] + DROP_BOUNCE:   # the landing settles
        v = f_since - HELD["drop"]
        cam["dy"] += H * 0.028 * math.exp(-0.45 * v) * math.sin(1.5 * v)
        cam["scale"] *= 1.03
    if tr == "reveal" and f_since < HELD["reveal"]:  # the new shot settles as the old one lifts away
        cam["scale"] *= 1 + 0.08 * (1 - ease_out(f_since / HELD["reveal"]))
    if look == "bw-punch":                           # punch in and hold closer
        cam["scale"] *= 1.08 * (1 + 0.05 * (1 - ease_out(f_since / 4)) if f_since < 4 else 1.0)
    if look == "film-look":                          # a little gate weave, moving 24 times a second
        n = int(t * 24)
        cam["dx"] += 1.6 * px * math.sin(n * 1.7)
        cam["dy"] += 1.2 * px * math.sin(n * 2.3 + 1.0)
        cam["scale"] *= 1.01
    return cam


def _warp(frame, scale, rot, dx, dy, W, H):
    M = cv2.getRotationMatrix2D((W / 2, H * 0.42), rot, scale)
    M[0, 2] += dx
    M[1, 2] += dy
    return cv2.warpAffine(frame, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def apply_camera(frame, cam, W, H):
    scale, dx, dy, rot = cam["scale"], cam["dx"], cam["dy"], cam["rot"]
    blur, amt, flash = cam["blur"], cam["amt"], cam["flash"]
    if blur == "spin" and amt > 0.05:
        acc = np.zeros(frame.shape, np.float32)
        spread = 5.0 * amt
        for s in (-1.5, -0.5, 0.5, 1.5):
            acc += _warp(frame, scale, rot + s * spread, dx, dy, W, H)
        frame = (acc / 4).astype(np.uint8)
    elif scale != 1.0 or dx or dy or rot:
        frame = _warp(frame, scale, rot, dx, dy, W, H)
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


# ------------------------------------------------------------------ looks
class Looks:
    """Whole-beat color looks: film look, black and white punch, rack focus."""

    def __init__(self, W, H):
        self.W, self.H = W, H
        v = np.arange(256, dtype=np.float32) / 255
        s = 0.5 - 0.5 * np.cos(np.pi * v)
        c = 0.55 * v + 0.45 * s                     # deeper blacks, brighter highlights
        sh, hi = (1 - c) ** 2, c ** 2
        lut = np.stack([c - 0.07 * sh + 0.09 * hi,   # red: warm highlights
                        c + 0.03 * sh + 0.02 * hi,
                        c + 0.10 * sh - 0.10 * hi], axis=1)   # blue: teal shadows
        self.film_lut = (np.clip(lut, 0, 1) * 255).astype(np.uint8).reshape(1, 256, 3)
        bw = np.clip((v - 0.5) * 1.45 + 0.5, 0, 1)
        bw = 0.5 - 0.5 * np.cos(np.pi * bw)
        self.bw_lut = (bw * 255).astype(np.uint8)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        r2 = ((xx - W / 2) / (W * 0.62)) ** 2 + ((yy - H * 0.45) / (H * 0.62)) ** 2
        self.vignette = np.clip(1 - 0.55 * r2, 0.35, 1).astype(np.float32)[..., None]
        rng = np.random.default_rng(11)
        self.grain = [cv2.GaussianBlur(rng.normal(0, 9, (H, W)).astype(np.float32), (0, 0), 0.7)[..., None]
                      for _ in range(4)]
        self.ellipse = np.clip(1.6 - 1.6 * (((xx - W / 2) / (W * 0.36)) ** 2 + ((yy - H * 0.55) / (H * 0.42)) ** 2),
                               0, 1).astype(np.float32)
        del xx, yy, r2

    def soft(self, frame, strength):
        k = 6
        small = cv2.resize(frame, (self.W // k, self.H // k), interpolation=cv2.INTER_AREA)
        small = cv2.GaussianBlur(small, (0, 0), 2.2 * strength + 0.3)
        return cv2.resize(small, (self.W, self.H), interpolation=cv2.INTER_LINEAR)

    def apply(self, frame, look, t, since, mask):
        if look == "film-look":
            g = cv2.LUT(frame, self.film_lut).astype(np.float32)
            luma = g.mean(axis=2, keepdims=True)
            g = (g * 0.8 + luma * 0.2) * self.vignette + self.grain[int(t * 24) % 4]   # a little less color
            return np.clip(g, 0, 255).astype(np.uint8)
        if look == "bw-punch":
            gray = cv2.LUT(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY), self.bw_lut)
            return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
        if look == "rack-focus":
            k = ease_in_out(since * TB / 12)            # focus pulls from the room to you over 12 frames
            subj = mask if mask is not None else self.ellipse
            subj = np.clip((subj - 0.3) / 0.4, 0, 1)
            w = (subj * (1 - k) * 0.85 + (1 - subj) * k)[..., None]
            blurred = self.soft(frame, 1.0).astype(np.float32)
            return (frame.astype(np.float32) * (1 - w) + blurred * w).astype(np.uint8)
        return frame


# ------------------------------------------------------------------ transitions
class Wipes:
    """Transitions that need the last picture of the outgoing beat: push, drop, reveal and four shape wipes."""

    def __init__(self, W, H, brand):
        self.W, self.H, self.brand = W, H, tuple(int(c) for c in brand)
        self.line = max(3, int(W / 180))
        self.cx, self.cy = W / 2, H * 0.40
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        self.dist = np.hypot(xx - self.cx, yy - self.cy)
        self.rmax = float(self.dist.max())
        self.angle = (np.arctan2(xx - self.cx, -(yy - self.cy)) % (2 * np.pi)) / (2 * np.pi)
        del xx, yy

    def compose(self, kind, old, new, f):
        W, H, L, brand = self.W, self.H, self.line, self.brand
        n = HELD[kind]
        p = min(1.0, max(0.0, f / n))
        if kind == "push":                       # the new shot pushes the old one off to the left
            e = ease_in_out(p)
            s = int(round(e * W))
            out = np.empty_like(new)
            out[:, :W - s] = old[:, s:]
            out[:, W - s:] = new[:, :s]
            kb = int(W * 0.07 * math.sin(math.pi * e)) | 1
            return cv2.blur(out, (kb, 1)) if kb > 3 else out
        if kind == "drop":                       # the new shot falls in from the top and lands
            y = int(round(H * (1 - p * p)))      # gravity: starts slow, lands fast
            out = old.copy()
            if y < H:
                part = new[y:]
                kb = int(H * 0.05 * p) | 1
                if kb > 3:
                    part = cv2.blur(part, (1, kb))
                out[: H - y] = part
                cv2.line(out, (0, H - y), (W, H - y), brand, L)
            return out
        if kind == "reveal":                     # the old shot lifts off the top like a curtain
            e = ease_in_out(p)
            s = int(round(e * H))
            out = new.copy()
            if s < H:
                band = min(int(H * 0.05), s)
                if band > 0:                     # a soft shadow under the lifting edge
                    sh = np.linspace(0.55, 1.0, band, dtype=np.float32)[:, None, None]
                    out[H - s: H - s + band] = (out[H - s: H - s + band] * sh).astype(np.uint8)
                part = old[s:]
                kb = int(H * 0.05 * math.sin(math.pi * e)) | 1
                if kb > 3:
                    part = cv2.blur(part, (1, kb))
                out[: H - s] = part
            return out
        dim = cv2.convertScaleAbs(old, alpha=0.5)
        if kind == "iris":                       # a circle opens from your face
            r = ease_out(p) * (self.rmax + L)
            out = np.where((self.dist < r)[..., None], new, dim)
            cv2.circle(out, (int(self.cx), int(self.cy)), int(r), brand, L, cv2.LINE_AA)
            return out
        if kind == "blinds":                     # eight slats open one after another
            rows = np.zeros(H, bool)
            sh = H / 8
            edges = []
            for s in range(8):
                ps = ease_out(min(1.0, max(0.0, (f - s * 0.55) / 5.5)))
                top = int(s * sh)
                bot = int(top + ps * sh)
                rows[top:bot] = True
                if 0 < ps < 1:
                    edges.append(bot)
            out = np.where(rows[:, None, None], new, dim)
            for y in edges:
                cv2.line(out, (0, y), (W, y), brand, L)
            return out
        if kind == "barn-doors":                 # the old shot splits down the middle and swings open
            e = ease_in_out(p)
            s = int(round(e * W / 2))
            out = new.copy()
            h = W // 2
            out[:, : h - s] = old[:, s:h]
            out[:, h + s:] = old[:, h: W - s]
            if s < h:
                cv2.line(out, (h - s, 0), (h - s, H), brand, L)
                cv2.line(out, (h + s, 0), (h + s, H), brand, L)
            return out
        if kind == "clock-wipe":                 # a hand sweeps round from twelve o'clock
            e = ease_in_out(p)
            out = np.where((self.angle < e)[..., None], new, dim)
            if e < 1:
                a = e * 2 * math.pi
                x2, y2 = self.cx + math.sin(a) * self.rmax, self.cy - math.cos(a) * self.rmax
                cv2.line(out, (int(self.cx), int(self.cy)), (int(x2), int(y2)), brand, L, cv2.LINE_AA)
                cv2.line(out, (int(self.cx), int(self.cy)), (int(self.cx), 0), brand, L, cv2.LINE_AA)
            return out
        return new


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
    looks = Looks(W, H) if any(b.get("look", "none") != "none" for b in beats) else None
    wipes = Wipes(W, H, caps.brand) if any(b.get("transition") in HELD for b in beats) else None
    head_top = H * 0.30
    fsize = W * H * 3
    i = 0
    last_report = 0
    last_bi, pic_prev, held = -1, None, None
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
        look = beat.get("look", "none")
        mask = subj = None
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
                if look == "rack-focus":
                    subj = mask if mask is not None else cv2.resize(m, (W, H))
        if looks is not None and look != "none":
            frame = looks.apply(frame, look, t, t - beat["in"], subj)
        if bi != last_bi:                      # a new beat: keep the last picture of the old one for the wipe
            held, last_bi = pic_prev, bi
        pic_prev = frame
        tr = beat.get("transition", "none")
        f_since = (t - beat["in"]) * TB
        if wipes is not None and tr in HELD and held is not None and f_since < HELD[tr]:
            frame = wipes.compose(tr, held, frame, f_since)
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
