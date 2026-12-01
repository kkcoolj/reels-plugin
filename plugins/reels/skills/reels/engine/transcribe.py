"""Word-level transcript with NVIDIA Parakeet (through sherpa-onnx), on this computer.

  python transcribe.py <video> <project folder> [--out words.json]

Writes <project>/words.json  [{"word", "start", "end"}...]  (seconds in the video, edges snapped to the sound)
       <project>/words.txt   one numbered word per line (the numbers autocut.py --drop takes)
       <project>/source.txt  the raw video's full path
       <project>/transcript.txt  (one line per sentence, with times)
       <project>/pauses.json     every gap between words longer than 0.25 s
"""
import argparse
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ffmpeg, fmt, run, save, tools  # noqa: E402

SR = 16000
MAX_CHUNK = 24.0   # seconds; split long takes at their quietest moment near this length


def load_audio(video, wav):
    run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", video, "-vn", "-ac", "1", "-ar", SR,
         "-c:a", "pcm_s16le", wav])
    with wave.open(str(wav)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return a


def chunks(a):
    """Cut points at the quietest 0.1 s window between 16 and 24 s from the last cut."""
    n = len(a)
    out, start = [], 0
    win = int(0.1 * SR)
    while n - start > MAX_CHUNK * SR:
        lo, hi = start + int(16 * SR), start + int(MAX_CHUNK * SR)
        seg = a[lo:hi]
        k = len(seg) // win
        energy = (seg[: k * win].reshape(k, win) ** 2).mean(axis=1)
        cut = lo + int(np.argmin(energy)) * win + win // 2
        out.append((start, cut))
        start = cut
    out.append((start, n))
    return out


def recognizer():
    import sherpa_onnx
    m = Path(tools()["parakeet"])
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(m / "encoder.int8.onnx"), decoder=str(m / "decoder.int8.onnx"),
        joiner=str(m / "joiner.int8.onnx"), tokens=str(m / "tokens.txt"),
        model_type="nemo_transducer", num_threads=4)


def words_from(result, offset, chunk_end):
    toks, ts = list(result.tokens), list(result.timestamps)
    durs = list(getattr(result, "durations", []) or [])
    words = []
    for i, tok in enumerate(toks):
        t = float(ts[i]) + offset
        d = min(float(durs[i]) if i < len(durs) and durs[i] else 0.08, 0.5)
        piece = tok.strip()
        if not piece:
            continue
        if piece in ",.?!;:" and words:
            # Punctuation carries the pause after a sentence in its duration. Keep the mark, never the pause.
            words[-1]["word"] += piece
            continue
        if tok.startswith(" ") or not words:
            words.append({"word": piece, "start": t, "end": t + d})
        else:
            words[-1]["word"] += piece
            words[-1]["end"] = t + d
    for w in words:
        w["end"] = min(w["end"], chunk_end)
        w["start"], w["end"] = round(w["start"], 3), round(max(w["end"], w["start"] + 0.05), 3)
    return words


FRAME = 0.01  # seconds per loudness frame


def loudness(a):
    """Loudness in dB per 10 ms frame, and the level that counts as sound for this recording."""
    hop = int(FRAME * SR)
    k = len(a) // hop
    rms = np.sqrt((a[: k * hop].reshape(k, hop) ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    floor = float(np.percentile(db, 10))
    speech = float(np.percentile(db, 90))
    thr = max(floor + 0.35 * (speech - floor), floor + 8)
    return db, thr


def refine(words, a):
    """Move each word's edges onto the sound itself: the model's times sit on an 80 ms grid and can run long."""
    db, thr = loudness(a)
    n = len(db)
    loud = db > thr
    model_len = [w["end"] - w["start"] for w in words]
    for i, w in enumerate(words):
        s, e = int(w["start"] / FRAME), int(w["end"] / FRAME)
        prev_end = int(words[i - 1]["end"] / FRAME) if i else 0
        nxt_start = int(words[i + 1]["start"] / FRAME) if i + 1 < len(words) else n
        # start: step back over sound that began up to 120 ms early
        j = s
        while j - 1 > max(prev_end, s - 12) and loud[j - 1]:
            j -= 1
        # end: last loud frame inside the word, then any sound that runs on up to 120 ms past it
        inside = np.where(loud[s:max(s + 1, e)])[0]
        end = s + int(inside[-1]) + 1 if len(inside) else e
        # a word has no silence over 0.25 s inside it: sound after such a gap is a breath or a click
        if len(inside) > 1:
            breaks = np.where(np.diff(inside) > 25)[0]
            if len(breaks):
                end = s + int(inside[breaks[0]]) + 1
        while end < min(nxt_start, e + 12, n) and loud[end]:
            end += 1
        w["start"] = round(j * FRAME, 3)
        w["end"] = round(max(end * FRAME + 0.03, w["start"] + 0.08), 3)
    for prev, nxt in zip(words, words[1:]):
        if prev["end"] > nxt["start"]:
            prev["end"] = nxt["start"]
    # Inside a stretch of continuous speech, share the time out by the model's own word lengths,
    # so no word is squeezed to a flash while the stretch's outer edges stay on the sound.
    runs, cur = [], [0]
    for i in range(1, len(words)):
        if words[i]["start"] - words[i - 1]["end"] > 0.05:
            runs.append(cur)
            cur = []
        cur.append(i)
    if words:
        runs.append(cur)
    for run in runs:
        if len(run) < 2:
            continue
        a0, a1 = words[run[0]]["start"], words[run[-1]]["end"]
        weights = [max(0.06, model_len[i]) for i in run]
        total = sum(weights)
        t = a0
        for i, wt in zip(run, weights):
            words[i]["start"] = round(t, 3)
            t += (a1 - a0) * wt / total
            words[i]["end"] = round(t, 3)
    return words


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("project")
    ap.add_argument("--out", default="words.json")
    args = ap.parse_args()
    proj = Path(args.project)
    (proj / "work").mkdir(parents=True, exist_ok=True)
    print("Reading the audio ...", flush=True)
    a = load_audio(args.video, proj / "work" / "audio16k.wav")
    rec = recognizer()
    words = []
    parts = chunks(a)
    for i, (s, e) in enumerate(parts):
        print(f"Transcribing part {i + 1} of {len(parts)} ...", flush=True)
        st = rec.create_stream()
        st.accept_waveform(SR, a[s:e])
        rec.decode_stream(st)
        words += words_from(st.result, s / SR, e / SR)
    words = refine(words, a)
    save(proj / args.out, words)
    (proj / "source.txt").write_text(str(Path(args.video).resolve()), encoding="utf-8")
    (proj / "words.txt").write_text("".join(f"{i:4d}  {fmt(w['start'])}  {w['word']}\n" for i, w in enumerate(words)),
                                     encoding="utf-8")

    pauses = []
    for prev, nxt in zip(words, words[1:]):
        gap = nxt["start"] - prev["end"]
        if gap > 0.25:
            pauses.append({"after": prev["word"], "start": prev["end"], "end": nxt["start"], "length": round(gap, 2)})
    save(proj / "pauses.json", pauses)

    lines, cur = [], []
    for w in words:
        cur.append(w)
        if w["word"][-1:] in ".?!":
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    num = {id(w): i for i, w in enumerate(words)}
    txt = "\n".join(f"[{fmt(l[0]['start'])} - {fmt(l[-1]['end'])}] (words {num[id(l[0])]}-{num[id(l[-1])]}) "
                    + " ".join(w["word"] for w in l) for l in lines)
    (proj / "transcript.txt").write_text(txt + "\n", encoding="utf-8")
    dur = len(a) / SR
    print(f"DONE  {len(words)} words, {len(pauses)} pauses over 0.25 s, {fmt(dur)} long. "
          f"Wrote {proj / args.out}, transcript.txt, pauses.json")


if __name__ == "__main__":
    main()
