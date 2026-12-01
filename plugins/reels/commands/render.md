---
description: Render the approved storyboard (a preview first, then the final reel and an upload copy)
argument-hint: "[project name]"
---
Use the reels skill's "Render" steps on the approved storyboard.

What they sent: $ARGUMENTS

- No project named: use the most recent project in `Reels/projects` whose storyboard they approved.
- The storyboard was never approved (no APPROVED from them in this conversation, and no `approved` in the project's `state.json`): say so in one line and show the storyboard again. Never render before APPROVED.
