# The reverse-reel rubric

Five perceptual layers, each scored, each tied to timestamps. The point is to
explain *mechanisms* (what happens, when, and why it holds attention), not to
summarise the topic. If you notice yourself writing "engaging editing" or
"strong hook" without a timestamp and a measurement next to it, rewrite the line.

For each item, the **Evidence** line says where to look. `manifest.json` and
`timeline.md` come from `prepare.py`. Measured numbers beat eyeballed ones;
use your eyes for anything that only looking can tell you (expression, text
styling, what is on screen).

---

## Layer 1: The 0–3 second hook audit

Judge it twice: **sound off** (the frames alone, as a scroller with muted
audio sees it) and then **sound on** (frames plus transcript and audio hits).
Phone viewers react to visual tension before they process speech.

| Check | What to record | Evidence |
|---|---|---|
| First-frame motion | Is something moving within 0.5 s (camera punch-in, gesture, UI animation, text slam), or is it a static talking head? | `pacing.motion_first_0_5s` (<2 static, 2–8 light, >8 strong) + `sheets/hook.jpg` |
| Frame-1 readability | Could a muted viewer tell what the video is about from frame 0 alone? | `frames/t_000.00.jpg` |
| Curiosity-gap alignment | Do the on-screen headline, the first spoken sentence and the visual subject all point at **the same** tension or promise? Quote all three. Mismatch = leak. | hook sheet + first transcript segment |
| Speech latency | When does the first word land? Under ~0.5 s is a cold open; over 1 s needs a strong visual to carry it. | `speech.first_word_at` |
| Pattern interrupt timing | Timestamp of the first cut **or** visual shift. High-retention short-form usually changes the picture between 1.5 s and 2.8 s. | `pacing.first_cut_at`, `pacing.first_visual_change_at`, `pacing.first_cut_in_1_5_to_2_8s_window` |

Score the hook 1–10 sound-off and 1–10 sound-on, and say what the gap between
the two scores means.

## Layer 2: Subject, face and body language

Only when a person is on screen. If nobody is, say so and skip.

- **Eye-line**: straight into the lens, or slightly off (interview style)? Does it change at key beats?
- **Where the face sits**: `placement.face` gives its median box, centre y/x, the share of time in the top half, centre or bottom half (a face in the bottom half under content above is the split-screen format), shot size by face height, and punch-ins (`size_changes`, face height jumping 25%+). Quote them: "face centred at y 71%, medium close-up (face 18–39% of frame height), content above it".
- **How the face looks on camera (measured, never eyeballed)**: lighting, exposure, grain, focus and light colour come **only** from `placement.face.quality` (measured on full-resolution frames pulled from the source) and from `sheets/face_closeup.jpg`. Contact sheets and `frames/` are downscaled and recompressed: clean footage looks soft or grainy there, and colours shift. So:
  - Quote the verdicts: exposure (clipped highlights / crushed shadows), noise (`clean` < 2.5, `slight grain` < 5), focus (`focus_detail` ≥ 0.10 = in focus), light direction (left/right ratio) and the room's light colour (read from the footage *beside* the face).
  - Never call footage dark, grainy, blurry or badly lit unless the verdict says so. If a creator disputes a lighting point, re-check the numbers rather than defending a thumbnail impression.
  - **Never comment on skin tone or skin colour**, and never treat darker or lighter skin as an exposure problem. Exposure is judged by clipping and crushed shadows only. "Warm light" describes the lamp, not the person.
  - A mismatch between the face footage and the graphics (e.g. warm amber face card under a cool white panel) is a *style* note, and should be framed as optional.
- **Objects in hand**: identify them on `sheets/face_closeup.jpg` (full resolution, face plus chest and hands). Creators very often hold a wireless mic, often with a furry windscreen, which can look like a stone, a pompom or a fidget toy in thumbnails. If you still can't tell, write "a small object held at chest height", not a guess.
- **Shot distance and crop**: tight (chest-up / face) vs mid vs wide. List the punch-ins and punch-outs with timestamps; soft shifts in `timeline.md` are candidates, so confirm them on the frames.
- **Micro-expressions on beats**: log expression changes against the transcript, e.g. frown or skeptical look on the *problem* beat, eyebrow raise or lean-in on the *secret / reveal* beat, smile on the payoff. Give a timestamp and the spoken words at that moment.
- **Physical anchors and props**: hand gestures that count or compare ("three things", fingers up), pointing at on-screen UI, holding a phone, laptop, whiteboard or product to make an abstract idea concrete.
- **Energy curve**: does delivery energy rise into the payoff, stay flat, or dip in the middle?

## Layer 3: On-screen text and typography

Tell the two kinds of text apart:
- **Captions**: verbatim subtitles of the speech (compare them with the transcript).
- **Hook / context overlays**: editorial text that is *not* simply what is being said (headlines, labels, numbers, "wait for it").

For each overlay: timestamp in/out, exact text, **measured position**, size, and style.

| Check | What to record | Evidence |
|---|---|---|
| Exact placement | For captions, headlines and callouts give the band (y top–bottom %), centre y, alignment, width % and line height (% of frame and px at 1920 tall). Captions are one consistent track: give its band and how much it moves (10–90% range). Headlines and callouts: list each with its timing. Counters and timers (`placement.counters`) are retention devices; give their position. | `placement.captions / headlines / callouts / counters`, `layout.json → elements`, TEXT rows in `timeline.md`, `sheets/placement_map.jpg` |
| Caption vs face | Below the chin, over the face, or above the head, and the gap. Captions over the mouth hide the expression; captions just below the chin keep eyes on the face. | `placement.face.caption_vs_face` |
| Safe zones | Does any text sit in the platform's UI (right-side icon column, bottom caption/username bar, top header)? Give the seconds and how far into the zone (`safe_zone_collisions_s`, per-element `safe_zone_hits`). A big creator breaking the rule is worth noting, not automatically a flaw. | `placement.*.safe_zone_collisions_s`, `sheets/safezones.jpg`, red outlines on `placement_map.jpg` |
| Hierarchy | One dominant line, or competing text blocks? | frames |
| Contrast and highlighting | White text with 1–2 colour-popped keywords? Pill/box backgrounds? Stroke or shadow? Word-by-word karaoke captions? Font weight and case. | frames |
| Reading dwell time | For each overlay: words ÷ seconds on screen. Comfortable reading is ≈3–4 words/s or slower; text that flashes faster than ≈5 words/s can't be read in one pass, which either loses people or (on purpose) drives a rewatch. Say which you think it is. | frame timestamps where the text first and last appears |
| Caption sync | Are captions on the word, early, or late? | transcript word times vs frames |

## Layer 4: Motion graphics, B-roll and pacing

Hard numbers first, then the qualitative read.

| Metric | Evidence |
|---|---|
| Average shot length (ASL) = duration ÷ shots | `pacing.average_shot_length_s` (viral tech / educational reels usually 1.8–3.2 s) |
| Cuts per 10 s, longest and shortest shot | `pacing.cuts_per_10s`, `pacing.shot_lengths` |
| Face vs B-roll / screen ratio | Classify every shot (face, screen recording, code zoom, diagram, B-roll, product, text card) from the frames after each cut; give the % of runtime for each. |
| Motion-graphic triggers | Every zoom keyframe, arrow/circle callout, progress bar, split screen, animated node reveal, sticker or meme insert. For each: timestamp, what it is, **where it sits** (box and zone), and **the spoken word that triggered it** (`near_word` on cuts, shifts and pop-ins). |
| Graphic placement | Where do pop-ins land (zone share), and do they avoid the face and the caption band, or overlap them on purpose? `layout.json → graphics` has every non-text change with a box: "pop-in (appears, then holds)" is a new element; "animated / moving region" is motion inside footage or an animation. Text boxes and the face/body area are masked out of this scan (speech movement would swamp it), so check stickers or graphics over the face by eye. Confirm the important ones on `placement_frames.jpg`. | `placement.graphics.pop_in_zone_share`, GFX rows in `timeline.md` |
| Pacing changes | Where does the cut rate speed up or slow down, and does it line up with the story beats? |

The scene detector misses some things (slow zooms, small overlays) and can
flag big motion inside one shot as a "shift". Check every claim against the
frames; the numbers are a starting point, not a verdict.

## Layer 5: Audio layer and structural arc

| Check | What to record | Evidence |
|---|---|---|
| Dead air | Every pause over 0.3 s inside the speech and every silence. Are pauses deliberate (dramatic beat before a reveal) or slack? | `speech.dead_air_gaps_over_0_3s`, `audio.silences` |
| Speaking rate | Words per second (≈2.5–3.5 is typical for fast short-form), and where it changes | `speech.words_per_second` |
| Music bed and ducking | Is there a bed under the voice? Does it duck under speech and swell in the gaps? | `speech.floor_during_speech_db` vs `speech.speech_level_db`, `speech.bed_guess` (heuristic; say so) |
| SFX density | Tactile SFX (whooshes on text pop-ins, clicks, risers, bass drops on reveals): list them with timestamps and what they sit on. Count per 10 s, leaving out hits marked `likely_speech_onset` (that's the voice coming back after a pause). | `audio.transients` (kind is a spectral guess; whooshes buried under speech are often missed), plus `+ cut` marks in `timeline.md` |
| Promise → payoff distance | Timestamp where the promise is made and where it is paid off; the seconds between them. Is there a mid-video re-hook (a second open loop) that keeps people through the middle? | transcript |
| Ending / loop | Does the last line or frame flow back into the first (seamless loop), cut off mid-thought, or end on a CTA? Compare the last frame with frame 0. | last frame + first frame + last transcript segment |

---

## Required output

Write the report to `<output_dir>/report.md` using this structure, then give
the user a short summary in chat with the path.

```markdown
# reverse-reel: <creator or file name>, <platform>, <duration>s

**Source:** <path or URL> · **Mode:** file / link / browser · **Transcript:** <model> / none
**Public numbers (if known):** views · likes · comments · shares/saves

## Verdict in 3 lines
<What makes it work, in plain words. The primary virality driver. The single most stealable move.>

## Scorecard
| Layer | Score /10 | One-line reason | How to improve *(user's own video only)* |
|---|---|---|---|
| Hook, sound off | | | |
| Hook, sound on | | | |
| Subject and delivery | | (lighting/focus wording must match `placement.face.quality.verdict`) | |
| On-screen text | | | |
| Pacing and motion graphics | | | |
| Audio and arc | | | |

**How to improve column.** Include it whenever the video is the user's own (they say "my video/reel", it's their account, or they ask how it will do). Leave it out when breaking down someone else's video; there, "Steal this" does that job. Each cell must:
- be **one concrete edit they can make in their editor or on their next shoot**, tied to a timestamp, position or number where possible: "Put the iceberg on screen at 0:00 and say 'Here are the 6 things under the surface'", not "make the hook stronger";
- target the reason in the same row, so the score would go up if they did it;
- be honest when a row is already strong (8+): give the one thing that would make it a 10, or write "Keep as is" and why;
- never suggest changing how the person looks (skin, face, body). Lighting setup, framing, wardrobe colour against the background, and graphics are fair game.

Then, right under the table, rank the **top 3 edits by expected impact** (usually the hook and save/share mechanics before polish).

## Key metrics
| Metric | Value | Typical for viral short-form |
|---|---|---|
| Duration | | |
| Shots / ASL | | 1.8–3.2 s |
| First visual change | | 1.5–2.8 s |
| First word at | | < 0.5 s |
| Words per second | | 2.5–3.5 |
| Face : B-roll/screen | | |
| Dead-air gaps > 0.3 s | | |
| SFX hits per 10 s | | |
| Promise → payoff | | |

## 1. Hook (0–3 s)
## 2. Subject and body language
## 3. On-screen text and typography
## 4. Motion graphics, B-roll and pacing
## 5. Audio and structural arc

## Placement map
| Element | Where (y top–bottom %, x %) | Size (line height px @1920 / width %) | When / how long | UI-zone status |
|---|---|---|---|---|
| Captions | | | | |
| Headline(s) | | | | |
| Callouts / counters | | | | |
| Face | centre y, x, shot size | | % of runtime | |
| Graphic pop-ins | main zones | | | |
<One line: the layout logic in plain words, e.g. "Headline locked in the top band under the UI bar, face in the bottom half, word-by-word captions just under the chin; graphics land in the empty middle between them.">

## Beat-by-beat timeline
| Timestamp | Visual / shot type | Face / motion graphic | On-screen text | Spoken line / audio cue | Retention mechanism |
|---|---|---|---|---|---|
| 0:00–0:02 | | | | | |

## Transferable skeleton
<The pure structure with the topic stripped out, as a timed formula, e.g.
0–3 s visual result → 3–8 s agitate the common mistake → 8–18 s three-step
visual proof → 18–20 s seamless loop CTA. Then a fill-in-the-blanks version
the user can apply to their own topic.>

## Primary virality driver
**<Rewatch / loop engineering | Save utility | Send / share friction>**: why,
with the evidence. Name a secondary driver if there clearly is one.

## Steal this / avoid this
- 3–5 concrete, timestamped moves to copy
- 1–3 weaknesses or things that would not transfer to the user's niche

## Confidence and limits
<What was measured vs. eyeballed, what was unavailable (e.g. no audio in
Browser mode), anything the detectors may have got wrong (including OCR
misreads or footage text counted as an overlay in the placement numbers).>
```

### Virality driver definitions

- **Rewatch / loop engineering**: the video is built to be watched again: an ending that flows into the start, text too fast to read in one pass, a detail hidden in a frame, a payoff that recontextualises the opening.
- **Save utility**: dense, reference-worthy value: code, a framework, a list, steps, prices, settings, a resource. People save it to come back to.
- **Send / share friction**: it makes people want to send it to someone: a polarising take, a hyper-relatable pain point, "this is so you", humour, or social currency.

Classify from the evidence (structure, density, ending, comments if
available), not from the topic alone.
