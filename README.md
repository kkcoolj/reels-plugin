# Reels for Claude

Drop a raw phone video in your Reels inbox, type `/reels:edit`, and get a captioned vertical reel. You approve a storyboard before anything renders.

Made by Kenny Jahng for The Builder Collective, a community for founders and operators putting AI to work. Built for Content Engine Day, Playbook 07. Learn more at https://www.thebuildercollective.ai.

## Install

In the Claude desktop app (Mac or Windows):

1. In the left sidebar, click **Plugins**. (Some versions show **Customize**: click it, then **Plugins**.)
2. Click **Add**, then **Add marketplace**, type `kkcoolj/reels-plugin` and confirm.
3. Find **reels** in the plugin list and add it.
4. Click **Code** at the top, check that the row under the message box says **Local**, and pick a folder such as Documents.
5. Type `/reels:setup` and click **Allow** when Claude asks to run setup. It ends with a READY line.

If adding the marketplace fails, download [reels-plugin.zip](https://github.com/kkcoolj/reels-plugin/raw/main/dist/reels-plugin.zip) and choose **Plugins > Add > Upload plugin** instead. Run every Reels command in the Code tab.

In Claude Code in a terminal, use `/plugin marketplace add kkcoolj/reels-plugin`, then `/plugin install reels@content-engine`, then `/reels:setup`.

After a change to `plugins/reels`, run `python3 scripts/build_zip.py` so the upload file matches.

About setup: the first run downloads about 1.2 GB, uses about 3 GB of disk, and takes 5 to 15 minutes. The editing tools, Node.js and HyperFrames install inside your Reels folder. Two things go outside it: HyperFrames keeps its copy of Chrome in its own cache folder, and HeyGen's HyperFrames skills go in your Claude skills folder. Setup also adds Node.js and HyperFrames to your PATH (a marked block in your shell profile on a Mac, your user PATH on Windows) so new Claude sessions can find them. Quit and reopen Claude if setup asks you to.

## Use

| Command | What it does |
| --- | --- |
| `/reels:setup` | Installs the editing tools on this computer, or repairs them |
| `/reels:style` | Sets your reel look from your DESIGN.md and reels you like |
| `/reels:edit` | Cuts the newest video in your inbox and opens the storyboard |
| `/reels:render` | Renders the approved storyboard: preview, then final |
| `/reels:post` | Posts or schedules the reel through your connected tools, after you type POST |

Your Reels folder (`~/Reels` on Mac, `C:\Users\<you>\Reels` on Windows):

- `inbox`: drop raw videos here
- `projects`: one folder per reel, with the storyboard
- `finished`: final reels and upload copies
- `done-raw`: raw videos after their reel is finished

## Effects

Every beat on the storyboard gets a move in, an optional look and a caption spot. Hover a card to preview an effect, click to swap it.

| Kind | Effects |
| --- | --- |
| Moves (14) | Straight cut, Punch-in zoom, Zoom blur, Whip pan, White flash, Screen shake, Spin, Push, Drop, Reveal, Iris, Blinds, Barn doors, Clock wipe |
| Looks (3) | Film look, Black and white punch, Rack focus |
| Captions (3) | Above head, Behind head, Long word shrink |

All 20 render in the plugin's own engine, so they need no extra installs.

## Promo videos with HyperFrames

Setup also installs HyperFrames 0.10.6 by HeyGen, which turns HTML animation into MP4 for the promo video playbook, plus Node.js to run it. If the computer already has Node.js 22.19 or newer, setup uses it. HyperFrames renders with the plugin's own FFmpeg.

Setup also copies HeyGen's three HyperFrames skills (hyperframes, hyperframes-cli and media-use) from the same release into your Claude skills folder, so Claude knows how to build and render HyperFrames videos with nothing else to install. If you already installed your own copy of one of those skills, setup leaves it alone.

## Acknowledgements

Created by Kenny Jahng for The Builder Collective (https://www.thebuildercollective.ai) and built for Content Engine Day on December 2, 2026, hosted by Kenny Jahng and Michael Lukaszewski.

The Reels plugin runs on open-source work: speech to text by NVIDIA Parakeet TDT 0.6B v2 (CC BY 4.0) through sherpa-onnx (Apache 2.0), video by FFmpeg, behind-head captions by Google MediaPipe (Apache 2.0), captions set in Inter (SIL Open Font License 1.1), Python by uv (Apache 2.0 or MIT), and promo video rendering by HyperFrames from HeyGen (Apache 2.0) on Node.js (MIT). Thank you to every maintainer.

The inbox, storyboard and effects catalog patterns are inspired by Reel Kit by Justyn Berkovits (MIT License).
