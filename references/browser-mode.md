# Browser mode: watching a reel in the user's browser

Use this when the user wants you to watch in their browser ("Chrome mode"),
when link mode can't download the video, or when the user is already on the
reel in a browser tab.

## Which browser tools to use

The steps below need five abilities: open a URL, read the page's text, run
JavaScript in the page, take a screenshot, and (ideally) chain several steps.
Use whatever browser automation your agent has:

| Agent | Browser tools | Open | Read text | Run JS | Screenshot |
|---|---|---|---|---|---|
| Claude Code / Claude apps, Claude in Chrome (`mcp__claude-in-chrome__*`; load them in one ToolSearch call) | the user's real Chrome | `tabs_create_mcp` + `navigate` | `get_page_text` | `javascript_tool` | `computer` (`screenshot`); chain with `browser_batch` |
| Any agent with the **Playwright MCP** server (Codex, Gemini CLI, Cursor, Claude Code…) | a Playwright browser | `browser_navigate` | `browser_snapshot` | `browser_evaluate` | `browser_take_screenshot` |
| Any agent with the **Chrome DevTools MCP** server | the user's Chrome | `new_page` / `navigate_page` | `take_snapshot` | `evaluate_script` | `take_screenshot` |
| Antigravity | its built-in browser agent | ask the browser agent to open the URL | ask it for the page text | ask it to run the snippet below | ask it for a screenshot at each timestamp |

Tool names differ between versions, so match by what each tool does. If your
agent has no browser automation at all, say so and offer Link mode (yt-dlp) or
ask the user to save the video and drop the file in.

A fresh automation browser (Playwright) is usually logged out, so Instagram may
hide the reel or the counts; the user's own Chrome (Claude in Chrome, Chrome
DevTools MCP connected to their Chrome) avoids that.

The user's sign-ins are theirs: don't like, follow, comment, save or share
anything, and don't change account settings. You are only looking.

## What Browser mode can and can't measure

You can't hear audio through browser automation, so there is no Whisper transcript and no audio
measurements. Say so in the report's "Confidence and limits" section, and mark
the audio-dependent metrics (first word, words per second, dead air, SFX,
music ducking) as *estimated* or *unavailable*. Burned-in captions or the
platform's own captions/transcript can stand in for the speech.

Browser mode is the best way to get the **public numbers** (views, likes,
comments, shares, saves), the post caption, and the **top comments**, which
help a lot when deciding the virality driver.

## Steps

1. **Open the reel.** List the open tabs first if your tools allow it. If the reel is already open, use that tab; otherwise open a new tab at the URL.

2. **Read the page.** Read the page text for the caption, creator, counts, audio/track name and visible comments. Scroll the comments panel once or twice if the counts suggest there's more worth reading.

3. **Take control of playback** by running this in the page:
   ```js
   const v = [...document.querySelectorAll('video')]
     .sort((a,b)=>b.getBoundingClientRect().height-a.getBoundingClientRect().height)[0];
   v.muted = true; v.pause(); v.currentTime = 0;
   ({duration: v.duration, w: v.videoWidth, h: v.videoHeight})
   ```
   If several videos are on the page (feeds), pick the one in view; the snippet takes the tallest.

4. **Step through it and screenshot.** For each timestamp: set `v.currentTime = t`, wait ~300 ms for the frame to paint, then screenshot. Schedule:
   - Hook: 0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0 s
   - Body: every 1 s up to 30 s, then every 2 s; cap the total at ~40 screenshots
   - The final 0.2 s, for the loop check
   If your tools can chain steps (e.g. `browser_batch`), chain the seek + wait + screenshot steps so each burst is one round trip. Keep a list of which timestamp each screenshot shows.

5. **Find cuts by eye.** Compare consecutive screenshots; where the shot changes, bisect (seek half-way and screenshot again) once or twice to pin the cut to ±0.25 s. That's accurate enough for ASL and the first-cut check.

6. **Captions/transcript.** YouTube Shorts: try the "…" menu → "Show transcript". TikTok/Instagram: read burned-in captions off the frames. Mark the transcript as *from on-screen captions* in the report.

7. **Analyse** with `references/rubric.md` like any other mode, and save the report to a folder the user can open (default `./reverse-reel/browser-<slug>/report.md`).

## Getting the full analysis out of Browser mode

The full audio analysis needs the video file. After Browser mode, offer once:
"Want the full audio analysis too? I can download this reel with yt-dlp
using your browser login (it reads that browser's cookies for this one download), or
you can save the video and drop the file in."
Only run `fetch.py URL --cookies-from-browser <chrome|firefox|safari|edge|brave>` if the user says yes.

## Placement in Browser mode

The measured placement pass needs frame files, so in Browser mode estimate
positions from the screenshots: give each caption, headline and graphic as a
% of the video's height from its top edge (measure against the video
element's box, not the browser window). Mark them "estimated" in the report.
If the user agrees to a download, Link mode gives the measured version.
