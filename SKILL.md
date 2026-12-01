---
name: reverse-reel
description: Reverse-engineers why a short-form video works (Instagram Reels, TikToks, YouTube Shorts) and produces a timestamped, measured breakdown of the hook, face and body language, on-screen text, exact on-screen placement of captions, headlines, motion graphics and the face (and where viral creators put theirs), pacing and motion graphics, audio and story arc, plus a beat-by-beat table, a transferable structural skeleton, and the primary virality driver. Works three ways - a dropped or local video file (best: local Whisper large-v3 transcription with word timestamps), a pasted link (downloaded with yt-dlp), or watching it live in the user's browser. Use this whenever the user shares a reel, TikTok, Short or vertical video file or link and wants it analysed, broken down, reverse-engineered, or explained - "why did this go viral", "what makes this hook work", "break down this reel", "steal the structure", "analyse this TikTok", "compare these two shorts", "where do big creators put their captions" - even if they don't say "reverse-reel".
---

# reverse-reel

Turn a short-form video into a forensic, timestamped breakdown that a creator
can copy from. Generic summaries ("great hook, engaging editing") are the
failure mode: every claim in the report should be tied to a timestamp and,
where possible, a measured number.

Scripts live in the `scripts/` folder next to this SKILL.md (call that `$S`).
The skill's location depends on the agent that installed it (for example
`~/.claude/skills/reverse-reel`, `~/.agents/skills/reverse-reel` or a project's
`.agents/skills/reverse-reel`), so resolve `$S` from wherever you read this file;
`check_setup.py` also reports it as `scripts_dir`. Use the Python interpreter that
`check_setup.py` reports as `python`.

### Works in any agent

This skill is plain instructions plus Python scripts, so it runs the same in
Claude Code, Codex, Antigravity, Gemini CLI, Cursor and any other agent that can
run shell commands. Where it says to:

- **Ask the user** with choices: use your agent's question or choice tool if it has one; otherwise ask in chat with a short numbered list and wait for the answer.
- **Run something in the background**: use your agent's background-task feature if it has one; otherwise run it in the foreground with a long timeout and tell the user it will take a few minutes.
- **Look at an image** (contact sheets, frames): open it with your agent's image-viewing tool (for example Read in Claude Code, `view_image` in Codex). If your agent can't view images, say so in the report's "Confidence and limits" section and base the visual layers on the measured numbers in `manifest.json` and `layout.json` only.
- **Use the browser**: see `references/browser-mode.md`, which maps the steps onto whatever browser automation your agent has.

## 1. Pick the mode

| The user gives you | Mode | Quality |
|---|---|---|
| A video file (dropped, attached, or a path) | **File** | Best: full frames + Whisper word-level transcript + audio analysis |
| A URL (instagram.com/reel/…, tiktok.com/…, youtube.com/shorts/…, youtu.be/…) | **Link**: download with yt-dlp, then the File pipeline | Same as File once downloaded |
| "Watch it in Chrome" / "open it in my browser", or link mode can't download | **Browser** (also called Chrome mode): see `references/browser-mode.md` | Visual only; no audio measurement, but gets public view/like/comment counts |

Several videos? Analyse each, then add a short comparison of what they have in
common (their shared skeleton is often the most useful output). Also run
`python3 "$S/compare_placement.py" <dir1> <dir2> ... --out <study dir> --platform ...`.
It writes `placement_comparison.md` (a per-video table plus a consensus on where
captions, headlines, the face and graphic pop-ins sit, how big the text is, and
UI-zone collisions) and `placement_comparison.jpg` (combined heatmaps and every
video's caption and headline bands). Include the layout consensus in the comparison.

### Ask which app

Before analysing, make sure you know which app the video is for, because the
platform's screen layout (safe zones), audience habits and what "viral" looks
like all differ. Ask the user, offering **Instagram Reels**, **TikTok** and
**YouTube Shorts** (multi-select is fine), unless the app is already
unambiguous: they named it, or every link is from one platform. A dropped file
never tells you the app, so ask for files. Use the answer for `--platform` in
`prepare.py` and in the report header.

### Niche study (no videos given)

When the user asks how a niche or kind of creator goes viral ("how do AI
creators go viral") without giving videos, ask which app(s) to study first,
and only search those apps. Then:

1. Search the chosen app for the niche in their browser (e.g. `instagram.com/explore/search/keyword/?q=<niche>`) and collect the post links from the results grid.
2. Rank them with public numbers: `yt-dlp --skip-download --dump-json <url>` gives likes, comments, date and caption. Instagram hides view counts when logged out, so rank by likes and comments; note a post's age when comparing (likes per day matter).
3. Pick about 6 top performers from **different creators** and a mix of formats, tell the user which and why, then run each through Link mode and finish with the cross-video comparison.

## 2. Check setup (every run, it takes a second)

```bash
python3 "$S/check_setup.py"
```

It returns JSON. Act on `actions_needed`:

- **`whisper-model` missing** (first-time users without a local model): don't
  download anything yet. Ask the user, with these choices:
  - **Download Whisper large-v3** (~3.1 GB, most accurate) → `python3 "$S/check_setup.py" --download large-v3`
  - **Download large-v3-turbo** (~1.6 GB, several times faster, nearly as accurate) → `--download large-v3-turbo`
  - **I already have it somewhere else**: ask where/which format; faster-whisper (CTranslate2), openai-whisper `.pt` files and mlx-whisper are all detected from their default caches.
  - **Skip transcription** → `python3 "$S/check_setup.py" --set skip_transcription=true` (saved, so they won't be asked again; the audio and speech layers will then be estimated from captions).
  Run the download in the background; it takes a while.
- **`faster-whisper` missing**: ask before installing (`pip install --user faster-whisper`), since it changes their Python environment.
- **`yt-dlp` missing** and the user gave a link: ask before installing (use the `install` command the report gives; without certifi the uv-installed yt-dlp can fail SSL checks). Until then, offer Browser mode or ask them to drop the file.
- **`ffmpeg` missing**: File and Link modes need it; ask before installing (use the `install` command the report gives for this OS). Browser mode still works.

If the user mentions they want speed over accuracy, `--set model=large-v3-turbo` switches the default.

## 3. Get the video (Link mode only)

```bash
python3 "$S/fetch.py" "<URL>"
```

Returns `{"video", "meta", "output_dir"}`. `meta.json` holds the caption, creator and public counts. Pass it to `prepare.py --meta`.

If it fails with a login/cookies hint (common on Instagram), ask the user which they prefer: retry with `--cookies-from-browser chrome` (or `firefox`, `safari`, `edge`, `brave`: whichever browser they're logged in with; yt-dlp reads its cookies for this one download), switch to Browser mode, or save the video and drop the file. Only use the cookies option after they say yes.

## 4. Extract the evidence (File and Link modes)

```bash
python3 "$S/prepare.py" "<video>" --out "<dir>" --platform instagram|tiktok|youtube [--meta <meta.json>]
```

Defaults: output to `./reverse-reel/<video name>/`, model from the saved config (large-v3). Transcription runs on the CPU and can take a few minutes for a 60 s reel on a laptop, so run it in the background and tell the user it's working. Add `--language xx` if you know the language; it skips detection and avoids mistakes on short clips.

It writes:

- `manifest.json`: probe, cuts and soft shifts (with the nearest spoken word), pacing metrics (ASL, first cut, motion in the first 0.5 s, shot lengths), audio (silences, transients classified as low-end hit / bright transient / broadband), speech stats (first word, words/s, pauses > 0.3 s, music-bed guess) and transcript summary.
- `timeline.md`: every event in time order, the backbone for the beat table.
- `transcript.json`: segments and word timestamps.
- `sheets/hook.jpg` (0–3 s every 0.25 s), `sheets/body_NN.jpg` (rest of the video; a red label = just after a cut), `sheets/safezones.jpg` (four frames with the platform's UI zones shaded).
- `frames/t_SSS.SS.jpg`: full-size frames for close reading of text and faces.
- **Placement** (`layout.json`, `manifest.placement`, `sheets/placement_map.jpg`, `sheets/placement_frames.jpg`): exact boxes for every caption, headline, callout, counter, face and graphic pop-in, measured with Apple's on-device Vision OCR and face detection (pytesseract/OpenCV fallback off macOS). All positions are fractions of the frame from the top-left, so "caption centre y 63%" means 63% of the way down. It also gives line heights in px on a 1080×1920 canvas, time on screen, collisions with the platform's UI zones, and where captions sit relative to the face. When a face is on screen it also pulls up to six full-resolution frames from the source and measures the face's exposure, noise, focus, light direction and the room's light colour (`placement.face.quality`), and writes `sheets/face_closeup.jpg`. It adds about 0.4 s per frame; the raw detections are cached in `layout_raw.json`. Skip it with `--no-layout`. Re-run it on an existing folder with `python3 "$S/layout.py" <dir> --platform ...`.

## 5. Look, then analyse

Read `manifest.json` and `timeline.md`, then **look at every contact sheet**:
hook first, then body sheets in order, then safezones, `placement_map.jpg` and
`placement_frames.jpg` (the boxes drawn on key frames, to check the placement numbers), and `face_closeup.jpg` (full-resolution face, chest and hands). Open individual frames
when you need to read text exactly, judge an expression, or check whether a
"soft shift" was a zoom, a graphic, or just movement.

Then work through the five layers in `references/rubric.md`. Read it now if you
haven't in this conversation; it defines each check, where its evidence is,
and the exact report template. A few principles:

- **Measured beats eyeballed.** Use the manifest numbers for ASL, first cut, first word, words/s, pauses and SFX timing. Use your eyes for what only eyes can tell: expressions, text styling, shot types, what's on screen.
- **Detectors make mistakes.** Scene scores miss slow zooms and flag fast motion; transient "kinds" are spectral guesses; the music-bed level is a heuristic. Confirm against frames and say what you couldn't confirm.
- **Hook sound-off first.** Judge the first 3 s from frames alone before reading the transcript, then again with sound. The difference is a finding in itself.
- **Faces: measure, don't guess.** Judge lighting, exposure, grain, focus and light colour only from `placement.face.quality` (full-resolution measurements) and `sheets/face_closeup.jpg`, never from contact-sheet thumbnails. Never comment on anyone's skin tone or skin colour. Identify anything in their hands on the close-up sheet (creators often hold a wireless mic), and if you can't tell what it is, don't guess.
- **Placement is measured, so quote it.** Say "captions centred at y 63%, about 90 px line height, just under the chin", not "captions in the lower third". OCR misreads stylised fonts, and text that is part of the footage (a word in a screen recording or a diagram label) can be counted as an overlay, so check the labels on `placement_frames.jpg` before you quote a number.
- **Name the trigger.** Each motion graphic, cut or SFX should be tied to the spoken word or beat that caused it.
- **Strip the topic for the skeleton.** The transferable skeleton must make sense for a completely different niche.

## 6. Deliver

Save the report to `<output_dir>/report.md` (template in the rubric). In chat,
give the 3-line verdict, the scorecard, the transferable skeleton and the
primary virality driver, then link the report file. **When it's the user's own
video**, the scorecard gets the "How to improve" column and the top-3 edits
(see the rubric), and both go in the chat summary too, since that's what
they'll act on. Keep the full beat-by-beat
table in the file rather than pasting it into chat for long videos.
