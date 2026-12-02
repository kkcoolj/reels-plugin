---
name: reels
description: Turns a raw talking-head phone video into a captioned vertical reel (9:16) on this computer. Cuts pauses and retakes, builds a storyboard page with an effect for every beat and alternatives from the effects catalog, and renders only after the person types APPROVED. Use for /reels:setup, /reels:style, /reels:edit, /reels:render, /reels:post, or when someone asks to edit a reel, a short, or a video in their Reels inbox.
---

# Reels

One raw video in, one finished reel out. The person never writes a prompt. They drop a video in the inbox, type `/reels:edit`, react to a storyboard, type APPROVED, and get a file.

## Ground rules

- Every script prints plain status lines (`READY`, `PASS`, `FAIL`, `PROBLEM`, `DONE`). Read them and act. A FAIL line says what to do: do it yourself and run the step again. Never ask the person to install anything or open a terminal.
- Never render before the person types APPROVED (or pastes it from the storyboard's Approve button).
- Never post, schedule or send anything before the person types POST.
- Speak plainly. The person is a church or ministry communicator, not an editor. Name a step by what it does ("cutting the pauses"), never by a file or script name.
- Long runs (setup, render) print progress. Pass short progress lines along so the person knows it is working.

## Paths

- `SKILL` is the folder that holds this file. Scripts live in `SKILL/engine`, setup in `SKILL/setup`, the effects catalog in `SKILL/effects`.
- `REELS` is the person's Reels folder: the `REELS_HOME` environment variable if set, otherwise `Reels` in their home folder (`~/Reels` on Mac, `C:\Users\<name>\Reels` on Windows). It holds `inbox`, `projects`, `finished`, `done-raw`, `STYLE.md`, `style.json` and the hidden tools folder `.tools`.
- After setup, `REELS/.tools/tools.json` names everything: `python` (the private Python with all libraries), `ffmpeg`, `ffprobe`, `segmentation` (true when behind-head captions work). Run every engine script with that `python`, never the system one:
  - Mac: `"$PY" "SKILL/engine/<script>.py" ...`
  - Windows (PowerShell): `& "$PY" "SKILL\engine\<script>.py" ...`
- For promo videos, `tools.json` also names `node` and `hyperframes` (the HyperFrames command script, version in `hyperframes_version`). When `hyperframes --version` does not print that version (a session that started before setup, or an older Node.js that comes first on Windows), run `"<node>" "<hyperframes>" <command>` instead, with `HYPERFRAMES_FFMPEG_PATH` and `HYPERFRAMES_FFPROBE_PATH` set to the `ffmpeg` and `ffprobe` paths. `hyperframes_skills` lists HeyGen's HyperFrames skills that setup copied from the same release: for a promo video, follow the `hyperframes` skill.
- Quote every path. Windows paths and Mac paths both contain spaces.

## Setup (/reels:setup)

Run once per computer. It is safe to run again: it skips what is already there and repairs what is broken.

- Mac or Linux: `bash "SKILL/setup/setup.sh"`
- Windows: `powershell -NoProfile -ExecutionPolicy Bypass -File "SKILL\setup\setup.ps1"`
- Check only, no downloads: add `--check`.

It downloads uv, a private Python 3.12, FFmpeg, the Parakeet speech model (the big piece), the Inter font, and the Python libraries, all inside `REELS/.tools`. For promo videos it also installs Node.js (skipped when Node.js 22.19 or newer is already there) and a pinned HyperFrames, and HyperFrames fetches its own Chrome. About 1.2 GB to download, about 3 GB on disk, 5 to 15 minutes. Outside the Reels folder, three things change: HyperFrames keeps Chrome in its own cache folder, HeyGen's HyperFrames skills (hyperframes, hyperframes-cli, media-use) are copied from the same release into the Claude skills folder (`~/.claude/skills`), and setup adds a marked block to the shell profile on a Mac (the user PATH on Windows) so new sessions can run `node`, `npx` and `hyperframes`. Run it with a long timeout (20 minutes) or in the background and watch its output.

When it prints READY, show the STATUS lines as a short table, pass on the credits line once, and give the full path of their Reels folder. If `segmentation` is false, say once that captions will sit above the head (behind-head needs MediaPipe, which did not install on this computer) and carry on. Everything else still works. The `node`, `hyperframes` and `hf skills` lines are for promo videos: reel editing works without them, so READY still prints, but fix a FAIL there by running setup again before a promo video. When setup prints the NOTE about reopening Claude, tell them once to quit and reopen Claude after setup.

Claude Cowork: the engine runs in Cowork's Linux workspace. Set `REELS_HOME` to a Reels folder inside a connected folder so the person can see the inbox and finished files, and run `setup.sh`. If a download is refused by the network, tell the person setup needs the Code tab of the Claude desktop app and stop.

## Style (/reels:style)

Goal: `REELS/STYLE.md` (for people) and `REELS/style.json` (for the engine).

1. Find their design system. Ask for their `DESIGN.md` from Playbook 02 (the Design System playbook) if they did not give a path; also look in the current folder and their Documents for `DESIGN.md`. Read it for the brand color, a second color, the text color and the heading font.
2. If they share 2 or 3 reels they like (links or files), look at them: caption size and position, how often the shot moves, music energy. Use what you see to pick the defaults below. Links: download with `"$PY" -m yt_dlp -o "REELS/projects/_refs/%(id)s.%(ext)s" "<link>"`, then pull a few frames with ffmpeg and look at them.
3. Ask only what neither source answers, at most three short questions, and only about the video (energy: calm, steady or punchy; captions in brand color or white; music on or off).
4. Write `style.json`:

```json
{"brand": "#7B4FD6", "second": "#F2C14E", "text": "#FFFFFF", "stroke": "#000000",
 "font": null, "bpm": 124, "music_level": 1.0,
 "defaults": {"hook": "punch-in", "point": "punch-in", "topic": "zoom-blur", "key": "white-flash", "cta": "screen-shake"}}
```

   - `font`: a full path to a .ttf or .otf on this computer, or null for Inter Black. Use the DESIGN.md heading font only if its file is on the computer.
   - `bpm`: 100 for calm, 124 for steady, 132 for punchy. `music_level`: 0 turns the beat off, 1 is the normal level under the voice.
   - `defaults`: one move id per beat role, from `SKILL/effects/*/effect.json` (kind "move").
   - Check the brand color against white text and the black stroke. If it is too dark to read as a highlight on video, use `second` as the highlight and say so.
5. Write `STYLE.md`: a short table of the same choices in plain words, plus where each came from (DESIGN.md, a reference reel, or their answer). Show it to them.

## Edit (/reels:edit), steps 1 to 4

1. **Pick the video.** No file named: the newest video in `REELS/inbox` (.mov, .mp4, .m4v). Say which in one line. Make a project folder `REELS/projects/<short-name>`, lowercase with hyphens, from the date and a word or two of the topic once you know it (rename after step 2 is fine).
2. **Transcribe.** `"$PY" "SKILL/engine/transcribe.py" "<video>" "REELS/projects/<name>"`. Read `transcript.txt`: each sentence shows its word numbers. `words.txt` lists every word with its number and time.
3. **Cut.** Never write the keep times by hand. Run:

   `"$PY" "SKILL/engine/autocut.py" "REELS/projects/<name>" --drop 14-25 --drop "and don't forget to"`

   - It always cuts every pause over 0.2 s (measured on the sound, so pauses hidden inside a word's time are caught too), every um and uh, and the dead air at both ends. Cuts leave about 0.1 s of air, a tight jump-cut pace.
   - You decide only what words to drop, with `--drop`: word numbers (`14-25`) or a phrase in quotes. A phrase drops its first match, which is the earlier take.
   - Retakes: when a line is started more than once, drop every earlier try and keep the last clean take.
   - Also drop false starts, a doubled word ("the the"), and filler phrases such as "you know" when the sentence reads clean without them.
   - Read WORDS THAT REMAIN out loud in your head. It must make sense as a script. If it does not, change the drops and run it again.

   Then run `"$PY" "SKILL/engine/cutcheck.py" "REELS/projects/<name>"` and continue only when it prints OK. It checks that no word is clipped and that no silence over 0.3 s is left in the edit. If it lists a PROBLEM, run autocut again with different drops; to cut a whole sentence, drop its word range.
4. **Storyboard.** Read `edit_words.json` (the words on the edited timeline) and write `beats.json`:

```json
{"title": "Christmas Eve invite check", "version": 1, "needs": [],
 "beats": [{"n": 1, "role": "hook", "in": 0.0, "out": 3.4, "transition": "none", "look": "none", "placement": "above",
            "zoom": false, "sound": "none", "emphasis": ["NEIGHBOR"], "why": "Open clean so the question carries it"}]}
```

   - Beats tile the edited video with no gaps: beat 1 starts at 0, each `in` equals the previous `out`, the last `out` is the edited length. Split at sentence or idea boundaries, usually 5 to 9 beats for a 30 to 60 second reel, each 2 to 6 seconds.
   - `role`: hook (first beat), point, topic (a new idea starts), key (the line they must remember), cta (the ask, usually last).
   - `transition`: the style default for that role, unless the content argues for another move. `none` on the hook is often strongest. Never the same move three beats in a row. The moves (ids from `SKILL/effects`, kind "move"): `none`, `punch-in`, `zoom-blur`, `whip-pan`, `white-flash`, `screen-shake`, `spin`, `push`, `drop`, `reveal`, `iris`, `blinds`, `barn-doors`, `clock-wipe`. Use the bigger ones (spin, drop, the four shape wipes iris, blinds, barn-doors, clock-wipe) on at most two or three beats, where a new idea starts or a key line arrives. A reel that changes effect on every beat feels busy.
   - `look`: `none` on most beats. A look holds for the whole beat: `film-look` for a story or a reflective line, `bw-punch` for the one line they must remember, `rack-focus` when they talk about focus or attention, or to set them apart from the room. At most two beats with a look, never two in a row.
   - `placement`: `behind` (caption tucked behind the head) on one or two beats that deserve weight, only when `segmentation` is true. Otherwise `above`.
   - `zoom`: true on the key beat and at most one more.
   - `sound`: whoosh on whip-pan, zoom-blur, spin, push, reveal and the four shape wipes; hit on white-flash, screen-shake, drop and the bw-punch look (the drop's hit plays when the shot lands); music-drop to cut the beat out under a key line, music-returns right after it. Otherwise none. Each effect's `sound` in its effect.json is the default pairing.
   - `emphasis`: one or two words per beat that get the brand color.
   - `why`: one plain line the person will read on the card.
   - `needs`: anything you could not decide that they should look at (a word the transcript may have misheard, a take you were unsure about).
   Then run `"$PY" "SKILL/engine/storyboard.py" "REELS/projects/<name>"`. It opens the storyboard page and prints a summary table. Paste the table into the chat, give the page's full path, and tell them: hover a card to preview each move and look, click a chip to swap it (or pick any move from the full list), add a note, then press **Copy my changes** and paste here, or press **Approve**.

**Stop here.** Wait for their reply.

### Changes to the storyboard

They paste lines like `beat 3: move Zoom blur -> Whip pan`, `beat 5: look Natural -> Film look` or a note. Apply each change to `beats.json` (and run autocut.py again with new `--drop` values if a note asks for a different cut, then cutcheck, then shift the beat times to the new edit), raise `version` by 1, run `storyboard.py` again, and paste the new table. Report one line per change saying what it now is. If a change could not be made, say which and why before the rest.

When they type APPROVED (or paste it), run `"$PY" "SKILL/engine/approve.py" "REELS/projects/<name>"` and go to Render.

## Render (/reels:render)

1. Refuse if the project is not approved: show the storyboard again and wait.
2. Preview: `"$PY" "SKILL/engine/render.py" "REELS/projects/<name>" --preview`. Small and fast (about 20 to 60 seconds). It opens the preview. Ask them to watch it and say FINAL, or tell you what to change.
3. A change after the preview: edit `beats.json` (raise `version`), run `storyboard.py --no-open`, run `approve.py` (they already approved the plan; this change is theirs), and render the preview again.
4. FINAL: `"$PY" "SKILL/engine/render.py" "REELS/projects/<name>" --final`. Full 1080x1920, a minute or two per 30 seconds of video. Over 45 MB it also writes an upload copy under 50 MB for posting. Then run `"$PY" "SKILL/engine/finish.py" "REELS/projects/<name>"`, which moves the raw video to `done-raw` and clears work files.
5. Check before reporting: the DONE line shows 1080x1920, the length matches the storyboard, and loudness is about -14 LUFS. Report the finished file's full path (and the upload copy's), its length and size, and offer `/reels:post`.

## Post (/reels:post)

1. Find a way to post: an Instagram or social posting connector or MCP server in this session (for example Composio, Zernio, Postiz or Buffer). If there is none, give them the upload copy's path (or the final file) and stop: they post it from their phone.
2. If they have more than one account, list them and ask which one.
3. Write the caption: a first line that earns the tap, two or three short lines, one call to action, three to five hashtags. Plain text in the chat, ready to copy.
4. Show the account, the caption, the file and the time (now or scheduled), and wait for POST. Then post, read back the post or schedule ID, and report it.

## Effects catalog

`SKILL/effects/<id>/effect.json` holds each effect: `id`, `name`, `kind` (move, look or caption), `roles` it suits, `what` it looks like in one line, `sound` it pairs with, `settings`, `needs` (for example segmentation), `better_with` (works without it, looks best with it) and `automatic` (applied by the engine, never chosen). The catalog holds 20 effects: 14 moves, 3 looks and 3 caption effects. The storyboard offers three alternative moves on every beat, every move in a full list, and every look. Effects the person saves later go in `REELS/my-effects/<id>/effect.json` and show up on the storyboard marked as theirs.

## When something goes wrong

- `NO PROJECT` or `MISSING`: a step was skipped. Run the step it names.
- `NOT APPROVED`: show the storyboard and wait for APPROVED.
- A file "is open in another app": ask them to close the video player and run the step again.
- The transcript mishears a name or word: fix the word in `edit_words.json` (keep its times), then rerun `storyboard.py`.
- Run `setup --check` whenever a tool error appears that you do not recognise.
