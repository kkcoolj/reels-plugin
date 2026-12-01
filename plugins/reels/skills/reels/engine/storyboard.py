"""Build the storyboard page: one card per beat, the effect chosen for it, and alternatives from the catalog.

  python storyboard.py <project> [--no-open]

Reads  <project>/cutplan.json, edit_words.json (from cutcheck.py), beats.json, and the Reels folder's style.json
Writes <project>/storyboard.html (and storyboard-v<N>.html), <project>/stills/, <project>/state.json
Prints the summary table to paste into the chat.

beats.json:
  {"title": "...", "version": 1, "needs": ["..."],
   "beats": [{"n": 1, "role": "hook", "in": 0.0, "out": 3.4,          # seconds in the EDITED video
              "transition": "none", "look": "none", "placement": "above", "zoom": false, "sound": "none",
              "emphasis": ["NEIGHBOR"], "why": "one line on the choice"}]}
roles: hook, point, topic, key, cta.  transition: an effect id of kind "move".  look: none or an effect id of kind
"look" (it holds for the whole beat).  placement: above | behind.
sound: none | whoosh | hit | music-drop | music-returns
"""
import argparse
import base64
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (EFFECTS, HOME, TEMPLATES, caption_groups, edit_to_src, ffmpeg, fmt, keep_segments, load,  # noqa: E402
                    open_file, probe, project_dir, run, save, tools)

SOUNDS = ["none", "whoosh", "hit", "music-drop", "music-returns"]


def catalog():
    out = []
    for p in sorted(EFFECTS.glob("*/effect.json")):
        out.append(json.loads(p.read_text(encoding="utf-8")))
    mine = HOME / "my-effects"
    for p in sorted(mine.glob("*/effect.json")) if mine.exists() else []:
        e = json.loads(p.read_text(encoding="utf-8"))
        e["mine"] = True
        out.append(e)
    return out


def alternatives(beat, cat, seg_ok):
    role = beat.get("role", "point")
    chosen = beat.get("transition", "none")
    moves = [e for e in cat if e["kind"] == "move" and e["id"] != chosen]
    moves.sort(key=lambda e: (0 if role in e["roles"] else 1 if "any" in e["roles"] else 2, e["id"] == "none"))
    alt_moves = beat.get("alternatives") or [e["id"] for e in moves[:3]]
    placements = ["above", "behind"] if seg_ok else ["above"]
    return {"transition": alt_moves, "placement": [p for p in placements if p != beat.get("placement", "above")]}


def kind_of(cat, eid):
    return next((e["kind"] for e in cat if e["id"] == eid), None)


def still(src, t, out):
    run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", src, "-frames:v", "1",
         "-vf", "scale=360:-2", "-q:v", "4", out])
    return "data:image/jpeg;base64," + base64.b64encode(Path(out).read_bytes()).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()
    proj = project_dir(args.project)
    plan, beats_doc = load(proj / "cutplan.json"), load(proj / "beats.json")
    words = load(proj / "edit_words.json")
    if not plan or not beats_doc or words is None:
        sys.exit("MISSING  cutplan.json, beats.json or edit_words.json (run cutcheck.py first).")
    style = load(HOME / "style.json", {}) or {}
    seg_ok = bool(tools().get("segmentation"))
    keeps = keep_segments(plan)
    cat = catalog()
    version = int(beats_doc.get("version", 1))
    (proj / "stills").mkdir(exist_ok=True)

    cards, problems = [], []
    for b in beats_doc["beats"]:
        n = b["n"]
        if kind_of(cat, b.get("transition", "none")) != "move":
            problems.append(f"beat {n}: unknown move {b.get('transition')}")
        if b.get("look", "none") != "none" and kind_of(cat, b.get("look")) != "look":
            problems.append(f"beat {n}: unknown look {b.get('look')}")
        if b.get("placement") == "behind" and not seg_ok:
            b["placement"] = "above"
        bw = [w for w in words if b["in"] - 0.01 <= (w["start"] + w["end"]) / 2 < b["out"] + 0.01]
        emph = {e.upper().strip(".,!?") for e in b.get("emphasis", [])}
        groups = [[{"w": x["word"].upper().strip(".,!?;:"), "e": x["word"].upper().strip(".,!?;:") in emph} for x in g]
                  for g in caption_groups(bw)]
        mid = edit_to_src((b["in"] + b["out"]) / 2, keeps)
        cards.append({
            "n": n, "role": b.get("role", "point"),
            "edit": [fmt(b["in"]), fmt(b["out"])],
            "src": [fmt(edit_to_src(b["in"] + 0.001, keeps)), fmt(edit_to_src(b["out"] - 0.001, keeps))],
            "len": round(b["out"] - b["in"], 1),
            "words": " ".join(x["word"] for x in bw),
            "captions": groups,
            "transition": b.get("transition", "none"), "look": b.get("look", "none"),
            "placement": b.get("placement", "above"),
            "zoom": bool(b.get("zoom")), "sound": b.get("sound", "none"), "why": b.get("why", ""),
            "alts": alternatives(b, cat, seg_ok),
            "still": still(plan["source"], mid, proj / "stills" / f"beat{n:02d}.jpg"),
        })

    data = {
        "title": beats_doc.get("title", proj.name), "project": proj.name, "version": version,
        "brand": style.get("brand", "#7B4FD6"), "second": style.get("second") or "",
        "needs": beats_doc.get("needs", []),
        "cuts": plan.get("cuts", []),
        "lengths": [fmt(probe(plan["source"])["duration"]), fmt(sum(b - a for a, b in keeps))],
        "effects": [{k: e.get(k) for k in ("id", "name", "kind", "what", "automatic", "mine")} for e in cat],
        "sounds": SOUNDS, "segmentation": seg_ok, "cards": cards,
    }
    page = (TEMPLATES / "storyboard.html").read_text(encoding="utf-8")
    page = page.replace("__TITLE__", html.escape(data["title"])).replace(
        "__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    out = proj / "storyboard.html"
    out.write_text(page, encoding="utf-8")
    (proj / f"storyboard-v{version}.html").write_text(page, encoding="utf-8")
    state = load(proj / "state.json", {}) or {}
    state.update({"storyboard_version": version, "approved": False})
    save(proj / "state.json", state)

    print(f"STORYBOARD v{version}  {out}")
    print("| Beat | Edited | Words | Caption | Move in | Look | Zoom | Sound |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    names = {e["id"]: e["name"] for e in cat}
    names["none"] = "Straight cut"
    for c in cards:
        w = c["words"] if len(c["words"]) < 48 else c["words"][:45] + "..."
        print(f"| {c['n']} | {c['edit'][0]}-{c['edit'][1]} | {w} | {c['placement']} head | "
              f"{names.get(c['transition'], c['transition'])} | "
              f"{'Natural' if c['look'] == 'none' else names.get(c['look'], c['look'])} | "
              f"{'on' if c['zoom'] else 'off'} | {c['sound']} |")
    if not seg_ok:
        print("NOTE  Behind-head captions are off on this computer (MediaPipe did not install), so every caption sits above the head.")
    for p in problems:
        print("PROBLEM  " + p)
    if not args.no_open:
        open_file(out)


if __name__ == "__main__":
    main()
