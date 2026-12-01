"""Write the cut plan: every pause, filler word and dropped retake removed, tight jump-cut style.

  python autocut.py <project> [--drop 14-25] [--drop "and don't forget to"] [--keep-fillers] [--gap 0.2]

Reads  <project>/words.json (from transcribe.py) and the raw video path from <project>/source.txt
Writes <project>/cutplan.json, then prints the cut table and the words that remain.

--drop takes word numbers from words.txt (a range like 14-25, or one number), or a phrase in quotes.
A phrase drops its FIRST match that is still kept, which is the earlier take when a line was repeated.
Use --drop as many times as needed. Pauses longer than --gap seconds are always cut.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import fmt, load, probe, project_dir, save  # noqa: E402

PAD_IN = 0.05    # air kept before the first word after a cut
PAD_OUT = 0.06   # air kept after the last word before a cut (word ends already carry 30 ms)
TAIL = 0.15      # air kept after the very last word
FILLERS = {"um", "uh", "umm", "uhh", "uhm", "er", "erm", "ah", "hmm", "mm"}


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def split_silence(proj, keeps, longest=0.3):
    """Cut any silence longer than `longest` still inside a keep, measured on the sound itself.
    Catches pauses the word times hide, such as a breath or a trailing sound counted as part of a word."""
    wav = proj / "work" / "audio16k.wav"
    if not wav.exists():
        return keeps
    import wave
    import numpy as np
    from transcribe import loudness
    with wave.open(str(wav)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    db, thr = loudness(a)
    quiet = db <= thr
    out = []
    for a0, b0 in keeps:
        i0, i1 = int(round(a0 * 100)), min(len(quiet), int(round(b0 * 100)))
        start, run = a0, None
        for i in range(i0, i1 + 1):
            q = i < i1 and quiet[i]
            if q and run is None:
                run = i
            elif not q and run is not None:
                if (i - run) / 100 > longest and run > i0 and i < i1:
                    out.append([round(start, 3), round(run / 100 + PAD_OUT, 3)])
                    start = i / 100 - PAD_IN
                run = None
        out.append([round(start, 3), round(b0, 3)])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--drop", action="append", default=[])
    ap.add_argument("--keep-fillers", action="store_true")
    ap.add_argument("--gap", type=float, default=0.2)
    ap.add_argument("--source", help="raw video path (default: source.txt in the project)")
    args = ap.parse_args()
    proj = project_dir(args.project)
    words = load(proj / "words.json")
    if not words:
        sys.exit("MISSING  words.json. Run transcribe.py first.")
    src = args.source or ((proj / "source.txt").read_text(encoding="utf-8").strip()
                          if (proj / "source.txt").exists() else "")
    if not src or not Path(src).exists():
        sys.exit("MISSING  the raw video. Pass --source \"<path>\".")
    dur = probe(src)["duration"]

    why = {}   # word index -> reason it is dropped
    if not args.keep_fillers:
        for i, w in enumerate(words):
            if norm(w["word"]) in FILLERS:
                why[i] = "filler"
    for d in args.drop:
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", d)
        if m:
            a, b = int(m.group(1)), int(m.group(2) or m.group(1))
            for i in range(a, min(b, len(words) - 1) + 1):
                why[i] = "retake or drop"
            continue
        target = [norm(x) for x in d.split() if norm(x)]
        found = False
        for s in range(len(words) - len(target) + 1):
            idx = list(range(s, s + len(target)))
            if all(i not in why for i in idx) and [norm(words[i]["word"]) for i in idx] == target:
                for i in idx:
                    why[i] = "retake or drop"
                found = True
                break
        if not found:
            print(f"NOT FOUND  \"{d}\" is not in the kept words. Check words.txt and use word numbers.")

    kept = [i for i in range(len(words)) if i not in why]
    if not kept:
        sys.exit("NOTHING LEFT  Every word was dropped.")
    keeps = []
    a = max(0.0, words[kept[0]]["start"] - PAD_IN)
    for p, n in zip(kept, kept[1:]):
        pe, ns = words[p]["end"], words[n]["start"]
        if n == p + 1 and ns - pe <= args.gap:
            continue
        b, c = pe + PAD_OUT, ns - PAD_IN
        if c - b < 0.05:          # the cut would remove almost nothing: split the gap down the middle
            b = c = (pe + ns) / 2
            if n == p + 1:
                continue
        keeps.append([round(a, 3), round(b, 3)])
        a = c
    keeps.append([round(a, 3), round(min(dur, words[kept[-1]]["end"] + TAIL), 3)])
    keeps = split_silence(proj, keeps)

    cuts = []
    edges = [[0.0, keeps[0][0]]] + [[keeps[k][1], keeps[k + 1][0]] for k in range(len(keeps) - 1)] + \
            [[keeps[-1][1], dur]]
    for a, b in edges:
        if b - a < 0.02:
            continue
        inside = [i for i, w in enumerate(words) if w["start"] >= a - 0.01 and w["end"] <= b + 0.01]
        text = " ".join(words[i]["word"] for i in inside)
        reasons = sorted({why.get(i, "") for i in inside} - {""})
        if not inside:
            removes, reason = "silence", f"pause, {b - a:.1f} s"
        else:
            removes, reason = text, " and ".join(reasons) or "pause"
        cuts.append({"n": len(cuts) + 1, "in": round(a, 3), "out": round(b, 3), "removes": removes, "why": reason})

    save(proj / "cutplan.json", {"source": str(src), "keep": keeps, "cuts": cuts})
    after = sum(b - a for a, b in keeps)
    print(f"CUT PLAN  {len(cuts)} cuts, {fmt(dur)} raw, {fmt(after)} after ({dur - after:.1f} s removed)")
    print("| Cut | Time in | Time out | Removes | Why |")
    print("| --- | --- | --- | --- | --- |")
    for c in cuts:
        r = c["removes"] if len(c["removes"]) < 60 else c["removes"][:57] + "..."
        print(f"| {c['n']} | {fmt(c['in'])} | {fmt(c['out'])} | {r} | {c['why']} |")
    print("\nWORDS THAT REMAIN")
    print(" ".join(words[i]["word"] for i in kept))
    print("\nNext: run cutcheck.py on this project.")


if __name__ == "__main__":
    main()
