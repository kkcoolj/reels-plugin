# Reels for Claude

Drop a raw phone video in your Reels inbox, type `/reels:edit`, and get a captioned vertical reel. You approve a storyboard before anything renders.

Built for Content Engine Day, Playbook 06 (The Builder Collective).

## Install

In the Code tab of the Claude desktop app (Mac or Windows):

```
/plugin marketplace add kkcoolj/reels-plugin
/plugin install reels@content-engine
```

Then type `/reels:setup`. The first run downloads about 1 GB, uses about 2 GB of disk, and takes 5 to 15 minutes. Everything installs inside your Reels folder.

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

## Credits

Speech to text: NVIDIA Parakeet TDT 0.6B v2 (CC BY 4.0) through sherpa-onnx (Apache 2.0). Video: FFmpeg. Behind-head captions: Google MediaPipe (Apache 2.0). Captions: Inter (SIL Open Font License). Python: uv (Apache 2.0 or MIT).
