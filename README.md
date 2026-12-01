<p align="center"><img src="assets/cover.jpg" alt="reverse-reel: find out exactly why a short video went viral"></p>

# reverse-reel

Give your AI agent a Reel, TikTok or YouTube Short. It tells you **why it works**, second by second, and gives you a structure you can copy.

Works with **Claude Code, Codex, Antigravity, Gemini CLI, Cursor** and other agents that support skills.

## Install

```bash
npx skills add statiiiix/reverse-reel
```

Then ask your agent:

> break down this reel: https://www.instagram.com/reel/...

You can also drop in a video file, or say *"watch it in my browser"*.

## What it shows you

### 1. The first 3 seconds, frame by frame

Every quarter second of the hook, with each cut marked in red.

<p align="center"><img src="assets/hook-sheet.jpg" width="560" alt="Hook contact sheet: the first 3 seconds every 0.25 s"></p>

### 2. Everything on screen, measured

It finds the captions, headlines, graphics and face in every frame and boxes them.

<p align="center"><img src="assets/detection.jpg" width="560" alt="Detected captions, graphics and face boxes on key frames"></p>

### 3. Where things sit, and whether the app's buttons cover them

A heatmap of the whole video, with Instagram's, TikTok's or YouTube's UI zones in red.

<p align="center"><img src="assets/placement-map.jpg" width="680" alt="Placement heatmap with the platform's UI zones"></p>

### 4. What viral creators have in common

Give it several reels and it compares them side by side.

<p align="center"><img src="assets/creator-comparison.jpg" alt="Where six viral AI creators put their captions, headlines, graphics and face"></p>

### 5. A full report

- A score for each part: hook, face, text, pacing, audio
- A beat-by-beat table
- The one thing that made it go viral
- A reusable structure for your own video
- For your own reels: the top 3 fixes

## You'll need

- Python 3
- [ffmpeg](https://ffmpeg.org)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp), for links
- A Whisper model for the transcript. The skill asks before downloading it.

Not sure what's missing? Run `python3 scripts/check_setup.py`.

<details>
<summary>Install by hand</summary>

Copy this folder into your agent's skills folder:

| Agent | Folder |
|---|---|
| Claude Code | `~/.claude/skills/reverse-reel` |
| Codex, Cursor, others | `~/.agents/skills/reverse-reel` |
| Antigravity | `~/.gemini/config/skills/reverse-reel` |
| Gemini CLI | `~/.gemini/skills/reverse-reel` |

```bash
git clone https://github.com/statiiiix/reverse-reel ~/.agents/skills/reverse-reel
```

</details>

---

<sub>Example images are from public reels by Nick Saraev, Create Content Club, Louis Raillé, Michael Quoc Ly, M Rohmanudin and Maverick Maltin, analysed with this skill. All rights belong to the creators.</sub>
