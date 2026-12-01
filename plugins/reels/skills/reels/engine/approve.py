"""Mark the current storyboard as approved, so render.py will run.

  python approve.py <project>

Run this only after the person types APPROVED (or presses Approve on the storyboard page and pastes it).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import load, project_dir, save  # noqa: E402


def main():
    proj = project_dir(sys.argv[1])
    beats = load(proj / "beats.json")
    if not beats:
        sys.exit("MISSING  beats.json in " + str(proj))
    state = load(proj / "state.json", {}) or {}
    state.update({"approved": True, "approved_version": int(beats.get("version", 1))})
    save(proj / "state.json", state)
    print(f"APPROVED  storyboard v{state['approved_version']} for {proj.name}")


if __name__ == "__main__":
    main()
