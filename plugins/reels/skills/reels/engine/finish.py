"""Tidy up after the final render: raw video to done-raw, work files removed, project notes kept.

  python finish.py <project>

Keeps: transcript, cut plan, beats, storyboards and state (small text files, so a reel can be re-edited later).
Removes: <project>/work and <project>/stills and preview.mp4.
Moves: the raw video from inbox to done-raw (only if it sits in the inbox).
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HOME, load, project_dir, save  # noqa: E402


def main():
    proj = project_dir(sys.argv[1])
    plan = load(proj / "cutplan.json") or {}
    state = load(proj / "state.json", {}) or {}
    if not state.get("final"):
        sys.exit("NOT FINISHED  There is no final render yet. Run render.py --final first.")
    for name in ("work", "stills"):
        shutil.rmtree(proj / name, ignore_errors=True)
    prev = proj / "preview.mp4"
    if prev.exists():
        try:
            prev.unlink()
        except OSError:
            print("NOTE  preview.mp4 is open in another app, so it was left in place.")
    src = Path(plan.get("source", ""))
    inbox = (HOME / "inbox").resolve()
    if src.exists() and src.resolve().parent == inbox:
        dest = HOME / "done-raw" / src.name
        n = 2
        while dest.exists():
            dest = HOME / "done-raw" / f"{src.stem} ({n}){src.suffix}"
            n += 1
        try:
            shutil.move(str(src), str(dest))
            plan["source"] = str(dest)
            save(proj / "cutplan.json", plan)
            print(f"MOVED  raw video to {dest}")
        except OSError:
            print(f"NOTE  Could not move {src.name} (open in another app?). Move it to done-raw yourself.")
    state["finished"] = True
    save(proj / "state.json", state)
    print(f"FINISHED  {state['final']}")
    if state.get("upload"):
        print(f"UPLOAD COPY  {state['upload']}")


if __name__ == "__main__":
    main()
