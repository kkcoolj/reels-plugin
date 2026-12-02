---
description: Set up reel editing on this computer (Mac or Windows), or repair it
---
Use the reels skill. Run its setup until it prints READY (SKILL.md, "Setup").

What they wrote after the command, if anything: $ARGUMENTS

- Tell them once, before it starts: the first run downloads about 1.2 GB and uses about 3 GB of disk (the big piece is the speech model) and takes 5 to 15 minutes on good Wi-Fi. It also installs Node.js, HyperFrames and the HyperFrames skills for promo videos. Then say in plain words what each stage is doing as it goes.
- Every FAIL line says what to do. Do it yourself, then run setup again. Never ask them to install anything by hand.
- When it prints READY, show the STATUS lines as a short table (tool, PASS or FAIL), pass on the credits line once, and tell them where their Reels folder is. If it printed the NOTE about reopening Claude, tell them to quit and reopen Claude so promo videos can find Node.js, HyperFrames and its skills.
- Next step: if there is no `STYLE.md` in their Reels folder, tell them to type `/reels:style`. Otherwise tell them to drop a video into `Reels/inbox` and type `/reels:edit`.
