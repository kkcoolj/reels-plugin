"""Check a cut plan before anything is built on it.

  python cutcheck.py <project>

Reads <project>/cutplan.json:
  {"source": "<raw video path>",
   "keep": [[start, end], ...],                       seconds in the raw video, in order
   "cuts": [{"n": 1, "in": 3.2, "out": 4.1, "removes": "um", "why": "filler"}, ...]}

Prints the cut table, the length before and after, the words that remain, any word a
keep boundary would clip (with the nearest safe boundary), and any dead air left inside a keep. Writes <project>/edit_words.json:
the remaining words on the edited timeline. Exit code 2 when a word would be clipped.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import edited_words, fmt, keep_segments, load, probe, project_dir, save  # noqa: E402

PAD = 0.04  # a cut point must sit at least this far outside any word it keeps


DEAD = 0.30  # silence longer than this inside a keep reads as dead air on a reel


def dead_air(proj, keeps):
    """Silent stretches longer than DEAD inside the kept video, measured on the sound itself."""
    wav = proj / "work" / "audio16k.wav"
    if not wav.exists():
        return []
    import wave
    import numpy as np
    from transcribe import loudness
    with wave.open(str(wav)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    db, thr = loudness(a)
    quiet = db <= thr
    out, t_edit = [], 0.0
    for a0, b0 in keeps:
        i0, i1 = int(a0 * 100), min(len(quiet), int(b0 * 100))
        run_start = None
        for i in range(i0, i1 + 1):
            q = i < i1 and quiet[i]
            if q and run_start is None:
                run_start = i
            elif not q and run_start is not None:
                if (i - run_start) / 100 > DEAD and run_start > i0 and i < i1:
                    s = run_start / 100
                    out.append(f"dead air: {(i - run_start) / 100:.2f} s of silence at {fmt(s)} in the raw video "
                               f"({fmt(t_edit + s - a0)} in the edit); cut it")
                run_start = None
        t_edit += b0 - a0
    return out


def main():
    proj = project_dir(sys.argv[1])
    plan = load(proj / "cutplan.json")
    words = load(proj / "words.json")
    if not plan or words is None:
        sys.exit("MISSING  cutplan.json or words.json in " + str(proj))
    keeps = keep_segments(plan)
    src = probe(plan["source"])
    problems = []
    for i, (a, b) in enumerate(keeps):
        if b <= a:
            problems.append(f"keep {i + 1} ends before it starts ({a} to {b})")
        if i and a < keeps[i - 1][1]:
            problems.append(f"keep {i + 1} overlaps keep {i}")
    clipped = []
    for w in words:
        for i, (a, b) in enumerate(keeps):
            inside_start = w["start"] < a < w["end"] or (a - PAD < w["start"] < a and w["end"] > a)
            inside_end = w["start"] < b < w["end"] or (b < w["end"] < b + PAD and w["start"] < b)
            if a < w["end"] and w["start"] < b and (inside_start or inside_end):
                side = "start" if inside_start else "end"
                safe = round(w["start"] - PAD, 2) if side == "start" else round(w["end"] + PAD, 2)
                clipped.append(f"keep {i + 1} {side} at {a if side == 'start' else b:.2f} clips \"{w['word']}\" "
                               f"({w['start']:.2f} to {w['end']:.2f}); move it to {safe:.2f}")
    dead = dead_air(proj, keeps)
    kept = edited_words(words, keeps)
    before = src["duration"]
    after = sum(b - a for a, b in keeps)

    print("CUT PLAN")
    print("| Cut | Time in | Time out | Removes | Why |")
    print("| --- | --- | --- | --- | --- |")
    for c in plan.get("cuts", []):
        print(f"| {c.get('n', '')} | {fmt(c['in'])} | {fmt(c['out'])} | {c.get('removes', '')} | {c.get('why', '')} |")
    print(f"\nLENGTH  {fmt(before)} raw, {fmt(after)} after cuts ({before - after:.1f} s removed)")
    print("\nWORDS THAT REMAIN")
    print(" ".join(w["word"] for w in kept))
    removed = [w["word"] for w in words if not any(w["start"] >= a - 0.001 and w["end"] <= b + 0.001 for a, b in keeps)]
    print(f"\nWORDS REMOVED ({len(removed)})")
    print(" ".join(removed) or "(none)")
    save(proj / "edit_words.json", kept)
    if problems or clipped or dead:
        print("\nPROBLEMS")
        for p in problems + clipped + dead:
            print("- " + p)
        sys.exit(2)
    print("\nOK  No word is clipped at any cut point, and no silence over "
          f"{DEAD:.2f} s is left inside the edit.")


if __name__ == "__main__":
    main()
