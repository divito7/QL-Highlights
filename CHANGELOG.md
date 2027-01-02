# Changelog

## 0.10.27

- **Progress (Matches → Overview).** Compares your stats with the period before: this week against last week, the last 3 months against the 3 months before, or your last 10/20/50/100 games against the ones before them. One line sums it up, and each stat (K/D, win rate, damage, score, Rail/LG/Rocket accuracy, impressives) shows a green or red arrow. Small changes count as "about the same".
- **Trend on the chart.** The Trend button draws each weapon's average over the last few games as a bold line, with the single games faded behind it. It's off by default. The chart has a new Last 10 option.
- **Head-to-head.** Click a player in Rivals, or pick one in the Player filter. **Against them:** your record, kills each way and K/D against them, how often you outscored them, by map, and your latest games against them. **As teammates:** your record together against your win rate without them, your K/D with them, your scores side by side, by map, and your latest games together.
- **Share card.** "Share card" in a game's summary makes a 1200×630 picture for Discord: map, result, your stats, accuracy by weapon and highlights. Copy it, or save it as a PNG.
- **Filters are easier to see.** Filters you've set turn orange, a Reset filters button clears them, and Stat line, Rivals, Best games and Games show which filters they cover.
- **Videos:** click a row to open its details and Re-render without playing the video.
- **Escape** closes the window on top: a picture, the share card, the render window or a game's summary.
- Hide HUD also hides the team list in team modes.
- Fixed: the Player filter left out games where that player left before the end.

## 0.10.26

**The first scan after updating takes longer:** direct rocket results changed, so every demo is checked again once.

- **New finder: Weapon kills.** Every kill of yours with the weapons you pick, on anyone: "all my grenade kills yesterday". Pick weapons the way you pick players: click the field for the list, or type a name. Splash kills count for their weapon.
- **Scan profiles.** The Scan page's Profile list loads every tab's finders and thresholds and the players picked, in one click. "Save as…" makes a new profile or replaces one; "My defaults" is your scan defaults, as before.
- **Tick all / Untick all** for the finders on the open tab.
- **Player picks sit inside their cards.** Kills on players and Deaths from players have their picker under the description, not in a box of its own.
- **On screen (Settings → Video and the render window):** Hide HUD, Hide gun, Still gun, Hide crosshair, Hide chat, Hide frag messages, Hide medals, Hide names, Hide teammate arrows, Mute announcer, Third person. They're set for the video only; your WolfcamQL settings aren't changed.
  - Hide HUD keeps frag messages unless you tick Hide frag messages too.
- **FOV per render.** The render window has a FOV field, and your presets keep it. Empty fields now show the FOV that will be used: Settings', or your WolfcamQL's own (read from its configs; a demo doesn't hold the player's FOV).
- **Trim on Re-render.** The Videos tab's Re-render window can start or end a clip earlier or later (−1 s / +1 s buttons or a value), without scanning again.
- **Fixed: Quad Damage splash counted as direct rockets.** A direct does 100 damage, or 300 with Quad; splash with Quad does 105–252. Checked on 60 FFA, TDM and CTF demos.
- **Fixed: Pixel rails only knew see-through surfaces from pak00.pk3.** All of Quake Live's pak files are read, block comments in shader files are skipped, and a Workshop map subscribed while the app runs is found.
- **Fixed: the render window said "No GPU encoder" on Linux** when renders would use the GPU through the app's own FFmpeg.
- **Fixed:** a FOV of 1–59 was saved but ignored (it's now raised to 60); one bad value in a clip's video settings dropped the rest; moving a recording between drives failed; a clip falling back to stock WolfcamQL encoded at the same time as the previous clip.
- Rail kills and Pixel rails say how fast they really are (under a second per demo with rail kills).

## 0.10.25

- **FOV setting.** Settings → Video has a field of view (60–170) for Preview and every render. Leave it empty to keep using your WolfcamQL's own. It goes only into the app's render folder, never your WolfcamQL settings.
- **Fixed: Re-render started the video playing.** Starting a render now closes the player instead of reopening it.
- **Fixed: finding highlights was about a third slower since 0.10.24.** Pixel rails looked up Quake Live's map packs again for every rail kill, listing 200+ Workshop folders each time. They're now found once per scan process: 40 demos take 7.9 s instead of 12.3 s, with the same results.
- **Fixed: highlight badges ran past the Matches table.** A game with many kinds of highlight now wraps them onto a second line inside the Highlights column.

## 0.10.24

- **New finder: Pixel rails.** Rail kills on a player who was mostly behind a wall. The app checks how much of them was in sight from your eye against the map's walls (7 × 9 points on their body), allowing for the server's lag compensation. At most 25% by default; you can change it on the Scan page and in Scan defaults. It works in every game mode and appears in the Matches tab's highlights.
  - Maps come from Quake Live's own pak00.pk3 and your Steam Workshop map packs. A demo on a map that isn't on this PC, or whose version doesn't match, finds no pixel rails.
  - About 0.25 s per demo with rail kills. In testing it found 10 in 150 demos, and two rendered clips showed the enemy all but hidden behind a pillar or a ledge.
  - Glass, grates and other see-through surfaces don't count as walls, nor do doors or curved surfaces. When unsure, a point counts as in sight.
- **New finder: Direct rockets.** Rounds where your rockets hit players directly at least this many times (2 by default): a direct does 100 damage, splash never more than 84. In modes without rounds it counts per life. The clip runs from the first direct to the last, and directs that killed name their victim. Across 60 test demos it found 38 rounds with 2 or more.
- **Rendering from a game's summary closes it.** Once the render starts, the summary closes and the Videos tab opens at its progress card, instead of the summary staying on top with no sign of the render.
- **Moments link to their game.** A moment's map opens that game's summary with the moment's highlight marked, as on the Videos tab.
- The demo reader (version 4) now also gives the position and size of the player each rail hit. Its notes now say correctly that a damage number's player is the attacker: a demo holds everyone's.

## 0.10.23

- **Faster batches.** When a clip needs encoding after it's rendered (Discord quality with x264's two passes), it's encoded while the next clip renders, instead of the next clip waiting for it.
- **Smaller time savings on every clip:**
  - WolfcamQL-Fast's audio is kept as it is when the video is encoded again, instead of being re-encoded.
  - The check for a GPU encoder runs when the app starts, not when the first render begins.
  - Each clip's demo is copied once instead of three times, and the render folder is set up once per batch.
  - The end of a recording is noticed sooner.
  - A video's length is read from the file itself instead of starting FFmpeg.
- **Linux: GPU encoding on AMD and Intel.** The FFmpeg the app downloads couldn't use AMD and Intel GPUs on Ubuntu 22.04/24.04, Debian 12 and similar, because it needs a newer libva than they ship. It now comes with its own libva 2.24.1 (a 84 KB download, fetched by itself if you already have the app's FFmpeg). The GPU's driver stays your system's own.
  - **Vulkan video** is tried too when NVENC and VAAPI don't work, for constant-quality videos. Discord's size cap uses x264 instead, since Vulkan's bitrate mode failed in tests.
  - **The FFmpeg that works is used:** if your system's FFmpeg can't use the GPU and the app's download can, videos are encoded with the app's.
  - **When the GPU still isn't used,** the render log names the driver part to install for your GPU and distribution.
- **The render card shows each step's time** under its name (e.g. "Render 21 s · Encode 16 s"), counting up while the step runs, so you can see which part is slow.

## 0.10.22

**Linux:** nothing to install any more. Download `QL_Highlights_0.10.22_linux.tar.gz`, unpack it, run `./ql-highlights.sh`, and accept the offer to download WolfcamQL-Fast: that's everything needed for videos. Windows: update in the app as usual.

- **Scan defaults (Settings).** Your own starting values for every finder, with Clan Arena, Duel and Freeze Tag tabs like the Scan page, so a stricter LG accuracy or a longer frag-run gap no longer has to be set before every scan.
  - **What uses them:** their thresholds are what Scan this game, Scan these games, the Matches tab's highlights and the Rounds view use. Before, those followed whatever the Scan page was last set to, so tweaking one scan could mark your games as not checked.
  - **The Scan page:** **Use my defaults** loads them into every tab, including which finders are ticked; **Save as my defaults** keeps the Scan page's settings as your defaults.
  - **In the card:** values that differ from the built-in ones are outlined, and hovering shows the built-in value. **Built-in values for this tab** puts a tab back.
  - **Duel and Freeze Tag** keep only what you changed on their tab, and follow Clan Arena's values everywhere else, like the Scan page.
  - **Nothing to redo when you update:** your defaults start as your current Scan page settings, so your Matches highlights stay checked. Changing a threshold later marks the games of that mode to be checked again.
- **Linux: one download for videos, nothing installed on the system.**
  - **WolfcamQL-Fast for Linux** now brings its own SDL2 2.30.10, FreeType 2.13.3 and OpenAL Soft 1.24.3, built from their release sources (checksums in its SOURCE.txt). From the system it uses only the graphics driver, the display (X11, Wayland) and sound (PipeWire, PulseAudio, ALSA), loaded when it runs. 10.2 MB, as `wolfcamql-fast-linux-x86_64-b2.zip` on the same pre-release; copies with the first Linux build are updated by themselves.
  - **FFmpeg** comes with it when the system has none: BtbN's static Linux build (about 65 MB), checked against its published checksum. A system FFmpeg is always preferred, also when it's installed later, because its VAAPI matches the system's.
  - **Tested on fresh Ubuntu 22.04 and 24.04, Debian 12, Fedora 41 and Arch** with no SDL2, OpenAL or FFmpeg installed: the app downloaded both, and a clip rendered with sound on each, using the bundled libraries.
  - **GPU encoding with the downloaded FFmpeg:** NVIDIA (NVENC) works. For AMD and Intel (VAAPI), BtbN's build needs libva 2.22 or newer (Arch, Fedora 41 and later): elsewhere, like Ubuntu 24.04, it encodes with x264, and the render log says to install the distribution's FFmpeg for GPU encoding.
  - **Clearer messages:** the pop-up says it's one download with no password; when only FFmpeg is missing it says so; Settings → Tools shows the command for your distribution only; a failed download names the part that failed, and Try again fetches only what's still missing.
  - **Build:** `packaging/linux/build_wolfcamql_fast.sh` builds it (the workflow's Linux job runs it), with the library sources pinned by checksum.
  - **Fixed:** the Linux refusal of setup's Windows tool downloads never took effect (another check answered first).
- **Windows: WolfcamQL comes to the front more reliably** for Watch, Preview and renders shown while they record. It now starts in a normal window rather than whatever state Windows picks. Each new window it makes while the demo loads is brought forward, and a minimized one is restored, for as long as it runs. Before, it stopped watching after the first 3 s in front. A window you switch away from yourself is left alone. When Windows refuses to bring it forward, it's at least placed on top.

## 0.10.21

**Linux:** download `QL_Highlights_0.10.21_linux.tar.gz`, unpack it, and run `./ql-highlights.sh` (Python 3.10+). To make videos, also install SDL2, FreeType, OpenAL and FFmpeg (Debian/Ubuntu: `sudo apt install libsdl2-2.0-0 libfreetype6 libopenal1 ffmpeg`), then accept the app's offer to download WolfcamQL-Fast. Settings → Tools says what's still missing. Windows: update in the app as usual.

- **Linux.** QL Highlights now runs on Linux too, with the same results as on Windows. On Linux: scanning, Moments, Matches, the event log and demo clips. Rendering, Watch and Preview still need WolfcamQL on Windows; their buttons are hidden on Linux, with a note.
  - **Linux download:** `QL_Highlights_<v>_linux.tar.gz` (0.6 MB): unpack, run `./ql-highlights.sh`, and optionally `--install-menu` for an application menu entry. It needs Python 3.10+ and, for its window, Chrome, Chromium, Edge or Brave (else the default browser).
  - **Updates in the app, as on Windows:** each release also carries `app-<v>-linux-r<runtime>.zip`, signed with the same release key, with the Linux demo reader. Install and restart works, and a broken update is set aside at the next start.
  - **One module for the differences:** `plat.py` holds:
    - the data folder (`~/.local/share/QL Highlights` on Linux);
    - native library names;
    - lower priority while scanning;
    - Show in folder;
    - deleting to the trash;
    - the app window;
    - finding Steam (native and Flatpak) and Quake Live under Proton.
  - **Folder pickers:** zenity or kdialog. The Settings and setup tools show only what Linux uses, and say "trash" instead of "Recycle Bin".
  - **Building it:**
    - `packaging/linux/build_libs.sh` (or the manual "Linux libraries" workflow) builds UDT from its source and our Rust reader on Ubuntu 22.04, so they run on older Linux versions too.
    - `packaging/build_linux.py` makes the download.
    - `release.py` adds the Linux files to a release when the libraries are present. It refuses a reader older than its source.
  - **Tested on Ubuntu 22.04 and 24.04**, as a normal user: install and menu entry, indexing, delete to trash, signed update and restart, a wrongly signed update refused, a broken update set aside. Highlights, event logs and reader output on 7 demos are identical to Windows.
- **Rendering, Watch and Preview on Linux.** With WolfcamQL-Fast for Linux (an 8 MB download the app offers, built from the same reviewed source as the Windows one), Linux renders like Windows: no window, frames piped into FFmpeg.
  - **Quake Live's game files** are linked straight from its Steam folder (Linux has no WolfcamQL install to borrow them from), as are the demo's Workshop items Steam has. WolfcamQL never tries to download Workshop items there: its Linux download path crashes.
  - **GPU encoding:** NVIDIA through NVENC, AMD and Intel through VAAPI; x264 otherwise. WolfcamQL-Fast's pipe doesn't know VAAPI, so a small wrapper runs its FFmpeg command with the VAAPI encoder. VAAPI's quality setting was measured against x264 on near-lossless renders: +4 matches (Sharing: SSIM 0.977 at 41.7 MB vs x264's 0.976 at 34.6 MB).
  - **What's needed:** SDL2, FreeType, OpenAL and FFmpeg from the package manager. Settings → Tools says what's missing, with the install commands for Debian/Ubuntu, Fedora and Arch; the system's FFmpeg is found by itself. Watch and Preview run in their own WolfcamQL-Fast home, so they can't disturb a render.
  - **Also fixed for Linux:**
    - x264's first pass wrote to a file named `NUL` (Windows' null device);
    - FFmpeg's encodes now run at lower priority, as on Windows;
    - a link to a Quake Live file that has since gone is replaced instead of skipped.
  - **Tested on Ubuntu 22.04** in a container with an Intel UHD 630 (software OpenGL, the GPU for encoding): WolfcamQL-Fast installed through the app's installer (checksum checked), then a 14 s clip rendered with the GPU, with x264, and at Discord's 8 MB cap, each at the right length with 48 kHz sound. Preview closed at the clip's end, and Watch played the whole game. Windows renders are unchanged: the same command line, settings and files as before.
- **Fixed: a second copy of the app could share the first one's port on Windows**, so requests reached the wrong copy (seen as "forbidden" errors). It now takes a free port.
- **Fixed: a copy that quit could delete the session file of a newer copy** that had just started.
- **Screenshot previews work without Pillow** (the full screenshot is shown).
- **Scanning's worker processes are started fresh ("spawn") on Linux too**, as on Windows, instead of copying the running app with its threads and locks.
- **Linux details:**
  - folder pickers say when zenity/kdialog are missing;
  - choosing your own `libUDT.so` is accepted;
  - a set-aside update can't linger through a restart;
  - the menu entry escapes unusual folder names;
  - Snap's Steam is found;
  - the window icon shows;
  - no WolfcamQL/FFmpeg searching on Linux.
- **Show in folder** says where the file is when there's no file manager to open.

## 0.10.20

- **Open a video's game from the Videos tab.** The map and date under a video's title in the player, and in the table's Moment column, open that game's summary (scoreboard, weapons, the end-of-match screenshot, Event log). Videos whose moment the app knows and whose demo is in your demo folder get the link (13 of 20 here).

## 0.10.19

- **Play from the render card.** Each finished clip in the render card has "▶ Play" beside "Show in folder" (was "Show video"): it opens the player under that video's row and scrolls it into view. A clip that stopped early gets "▶ Play short video".
- **Tidier player panel:** Re-render… and Show in folder are smaller and sit at its top right, beside a ˄ chevron that collapses the row (was a Close button). The Re-render explanation moved into the button's tooltip.
- **Fixed: Render counted a moment that wasn't in the list.** A moment picked in an earlier moments list stayed picked after opening another scan, so Render said "1 clip" with nothing ticked (and "2 clips" with one). Picks not in the current list are now dropped. Picks hidden by a filter or search still count, and the note beside Render says how many are hidden.
- **The note beside Render** says renders run in the background with no window when WolfcamQL-Fast is used, instead of always warning about WolfcamQL windows.
- **Fixed: changing a Clan Arena finder setting froze Duel and Freeze Tag at the old value** instead of them following it. Only options you change on the Duel or Freeze Tag tab are kept as theirs.
- **Scan names show a mode's other differences**, e.g. "Duel: Flicks (speed 1200)", not only different minimums.
- **Re-render keeps the video's own "From scan"** instead of the scan that happened to be open.
- **Re-render is unavailable when the clip's demo is gone** from the demo folder, with the reason on hover, instead of failing partway through.
- **Fixed: the player kept playing after leaving the Videos tab**, and reopened and played again on coming back. Leaving the tab now stops and closes it.

## 0.10.18

- **Fixed: renders with the Cinematic look hung with WolfcamQL-Fast** and sat at 0% until the time limit. WolfcamQL takes only 31 "+" commands (and 1024 characters) from its command line and silently drops the rest; Cinematic's extra settings pushed `+demo` past the limit, so the demo never loaded. Render settings now go into the render folder's own autoexec.cfg (your autoexec.cfg lines are kept at its top; your own file is never changed), leaving 5 commands on the command line, for stock WolfcamQL too.
- **A WolfcamQL-Fast that writes nothing for a minute is now stopped** and the clip rendered with your WolfcamQL instead, rather than waiting for the full time limit (about 3½ minutes for a 14 s clip).
- **Watch videos in the app.** The play button on a Videos row opens a player under it, with how the video was made: settings, encoder, clip length, size and when it was rendered. The folder button shows the file in Explorer as before.
- **Re-render from the player.** Re-render… opens the render window with that clip and its own settings, to change the preset, resolution, look or quality without going back to the Moments tab. The new video is saved beside the old one. Videos rendered before this version can be re-rendered when their moment is still in a saved scan (11 of 18 here).
- **Settings column on the Videos tab**, e.g. "Discord clip · 1080p 20 MB", so two renders of the same moment can be told apart.
- **Every video keeps its own record**, so rendering a moment again no longer wipes the older video's details (why some rows showed no moment).
- **The render log shows how long each step took**, e.g. "(0:48: cut 3 s · render 21 s · encode 22 s)".

## 0.10.17

- **Scan page tabs by game mode: Clan Arena, Duel and Freeze Tag.** Each tab has its own finders and thresholds, and every demo is scanned with its own mode's settings, so one date range covering CA and duel games uses the right set for each. Clan Arena's settings also cover every other mode (TDM, CTF, FFA, unknown). Duel and Freeze Tag start as a copy of your Clan Arena settings, without the round finders (Kills per round, Impressive rounds, Last standing), which are Clan Arena only for now; mode-specific finders will be added to their tabs. Each tab shows how many demos of that mode are in range. Scan this game, Scan these games and the Matches tab's highlights use each game's own mode too. Saved scans remember every mode's settings, and a scan's name lists a mode's finders when they differ from Clan Arena's. Duel and Freeze Tag keep only the settings you change on their tabs; everything else follows Clan Arena, including later changes. Adding the tabs doesn't make the app look through your games again. Changing a tab's settings rescans only that mode's games on the next scan; on the Matches tab, changing any mode's thresholds marks games "not checked", as changing Clan Arena's always has.
- **Discord clips encode faster.** x264's two passes use its "fast" preset instead of "medium": about 17% quicker (15.7 s instead of 18.8 s for a 14 s clip at 20 MB) with no visible difference (SSIM 0.965 vs 0.966).
- **Tidier Videos table.** One line per video: long names, moments and scans are cut short with "…" (hover for the full text), the text is a little smaller, and Show video / Show demo clip are icon buttons beside Delete.

## 0.10.16

- **Render progress on the Videos tab.** Starting a render opens a panel with every clip in the job: its steps (Cut, Render, Encode or Save, Done) as they happen, a live percentage while WolfcamQL-Fast renders, how long each clip took and which encoder made it, and why any clip failed. Above them, an overall bar with the time elapsed and an estimate of the time left. When it finishes it sums up the job, with **Retry failed** (same clips, same video settings) and a link to each video. Clicking the progress text at the top also opens it.
- **Faster renders with WolfcamQL-Fast** (a fork of WolfcamQL by TenckHitomi). The app offers it in a pop-up, like updates (a 27 MB download from this project's GitHub releases, checked against a fixed checksum; also in Settings and the render window). Once it's installed, clips render without a window and each frame goes straight to FFmpeg: about twice as fast, with no multi-GB capture files. Discord quality still gets x264's two passes, from a near-lossless first video. Your own WolfcamQL is only read, for the game files and your look; its older game DLLs are kept out. If WolfcamQL-Fast fails on a clip, that clip is rendered with your WolfcamQL instead, and the log says why. A checkbox under the WolfcamQL path in Settings turns it off.
- Freeze tag: thawing a teammate no longer counts as a kill in any finder (frag runs, kills per round, multikills and so on), the kill lists, round totals or per-player kill counts. Thaws are their own stat: a "thaws" figure in the match summary, and your thaws are shaded separately in the event log. Freeze tag games are re-read once to split them out.
- **Render a round's highlights from the match window.** When the part picked in the event log has highlights (best burst, Last standing, LG kills, frag runs and anything else the finders found), a **Render highlight** button appears beside Render round. With several, it opens a list of them, each with **Add** (to Moments) and **Render**. A highlight keeps its own kind, colour and details in Moments and gets your usual lead-in and lead-out, like a scanned moment.
- **Tidier clip bar.** Save demo clip and Save demo clip & open moved into a "⋯" menu beside Watch part. The main button says what it renders: Render round, Render rounds or Render clip.

## 0.10.15

- **New finder: Kills per round.** Rounds where you got at least a set number of kills (default 4, off by default), clipped from your first kill of the round to your last. Titles read like "5 kills in round 13 · 52 s", with the weapons and who you killed. It also shows as a Highlights badge on the Matches tab.
- **Checkboxes stay centred when ticked.** Ticking one moved it about 2 px down in its row.
- **Fixed: Render did nothing with a saved preset selected** (Discord clip, Movie / editing…). Pressing Render saved the preset choice and started the render at the same moment; both wrote the settings file, Windows refused one of the writes and the render never started. Settings and other files are now written one at a time, with a few retries if another program briefly holds a file, and the preset choice goes with the render request. A request the app fails to answer now shows a message instead of nothing.

## 0.10.14

- Fixed a startup crash in 0.10.13 (`UnboundLocalError: cannot access local variable 'http'`) caused by a local `import http.client` inside `main()` shadowing the top-level `http.server` import.

## 0.10.13

- **Rail kill clips start at the first rail hit.** The finder counts every rail that hit the player during their life, which can be half a minute or more, but clips started 5 s before the kill, so they often showed only the last hit or two (31 of 38 rail kills in 150 recent games). Clips now start at the first of those hits, and titles say how long it took, for example "Rail kill · 3 hits in 11 s". Saved scans are redone once (engine version 5).
- **Security hardening.**
  - Fixed escaping of single quotes and removed inline HTML event handlers in the UI (closes a screenshot-filename script injection path).
  - Added Content-Security-Policy (with per-request script nonce), `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, and `Origin` checks on POST requests.
  - Validated all keys, types, ranges, and executable names on `POST /api/settings`; restricted thumbnail serving to image extensions inside the screenshots folder.
  - Passed file/folder picker text via environment variables instead of PowerShell string interpolation.
  - Hardened the updater and tool downloader: HTTPS GitHub-only redirects, NTFS ADS (`:`) and extension checks, zip extraction size caps, and version validation in the launcher's `current.txt` handling.
  - Stopped writing the session key to stdout / `app.log`, and verified the running server via `/api/ping` before reusing `.session`.
- **Reliability & rendering fixes.**
  - Atomic JSON writes (temp file + replace) with `with open(...)` across settings, moments, renders, scans, and caches; added request JSON/size guards (`400`/`413`) and locks around job state and render records.
  - Fixed the commented-out `"cpu_use": "balanced"` default and blocked settings changes during any running job.
  - Isolated per-request temp folders for event logs (fixes concurrent `/api/events` races).
  - Multi-part split AVI recordings are now concatenated instead of dropping extra segments; two-pass `x264pass` temp files moved to `work/`; Stop/Cancel now interrupts active FFmpeg encodes.
  - Wrapped `AttachThreadInput` in `try/finally` and removed synthetic Alt key presses when bringing WolfcamQL to the front.
- **CPU, memory & speed optimizations.**
  - Capped "Light" CPU mode at 4 workers, shut down the worker pool gracefully after jobs finish (frees idle RAM and avoids orphaned temp folders).
  - Single `os.scandir()` pass per demo folder instead of repeated stat calls, and cached video reconciliation.
  - Faster kill-feed enrichment, event-log round/player lookups (`bisect`), and Impressive round grouping.
  - Rust demo reader (`qlhdemo`): halved entity state size (`i32`), removed per-event `format!` allocations, added file/output size caps (256 MB), FFI null checks, and sound boxed-slice deallocation.

## 0.10.12

- **GPU video encoding.** The render window has an Encoder choice. Auto, the default, encodes Editing and Sharing quality on the graphics card (AMD, NVIDIA or Intel, whichever works on this PC) and Discord clips with x264, which looks clearly better under a size limit. A GPU encode is about 5x faster at the same quality, with files about 40% larger. If the GPU encoder fails, the clip is encoded with x264 instead and the render log says so. Each video's record notes which encoder made it.
- **x264 uses the "medium" preset** instead of "slow": encodes about 35–40% faster with practically the same quality.
- Matches: a slimmer filter card. Date ranges sit beside the title, the filters are one row of compact controls
  (game type, map, result, player search, weapon, at least N highlights) and the highlight chips one slim line.
- Matches: the scan button only shows when listed games haven't had their highlights checked yet, as "Scan N
  unchecked games"; with highlight filters on, a note says how many unchecked games are missing from the list.
- Matches: the stat line is one panel with thin dividers instead of a box per number, with shorter labels.
- Event log: "Add to Moments" and "Render video" next to Your own clip. A round, a highlight or From/To picked
  there goes into the Moments list (as "Your clips", with its exact start and end, kept in the open scan too) to
  preview and render with the rest, or straight to the render window. No need to scan for it.

## 0.10.11
- Matches: "Scan these games" now finds every highlight in exactly the games listed (every finder but Kills on /
  Deaths from players, with your thresholds), like Scan this game, and opens them on the Moments tab to preview and
  render; it's kept in Scans as "All highlights · N games". It no longer changes the Scan tab, which stays the place
  to pick finders, settings, a time frame or demos. Games already looked through are instant.
- Matches: the separate "Find highlights in N games" button is gone; Scan these games does that for the games
  listed (pick All time with no filters for every game). A note says how many listed games aren't checked yet.
- Matches: click a highlight badge to open that game straight on its Rounds with My results and Highlights first;
  the rounds with the highlight you clicked are marked and listed on top.

## 0.10.10
- Fixed Last standing listing rounds you didn't win alone (for example "won 1v4 · 0 kills after" while a teammate
  was still alive). Who starts each round came from the scoreboard's alive marks, which during the countdown still
  show the round before, so players who had died then were missed. Everyone on red or blue now counts, and a
  teammate the roster missed who kills or dies later cancels it. Enemies your teammate took down in the instant you
  became last aren't counted as yours (trinity's "1v4" is now 1v3).
- Last standing: rounds won when the round timer ran out, with enemies still alive, are now listed as
  "won 1v2 on time" (they showed as 1v0 and were hidden).
- Saved scan results are redone once (engine version 4), so the wrong Last standing moments go away.
- Matches: a Highlights column shows each game's highlights as badges (Rail streak ×2, Frag run, Last standing...;
  hover one for the details), from every finder but Kills on / Deaths from players, with your thresholds. Filters
  above the games: which highlights (Rail streaks, LG kills...), a weapon (Railgun, Lightning...) and "at least N",
  so you can list, say, games with 2+ railgun highlights; the Highlights column sorts by count too. A game's
  highlights are found when you open it, when "Index new demos" reads new games, or for all games at once with
  "Find highlights" (about 50 ms a game in the background: around 7 minutes for 8,000 games). Changing a finder's
  thresholds makes them be looked for again.

## 0.10.9
- New finder, Last standing: Clan Arena rounds your team won while you were its last player alive, titled with how
  many enemies were left (for example "Last standing · won 1v3"). "Min enemies" sets how many there must have been.
  Rounds where your team started with only you don't count.
- Renders and previews no longer touch your WolfcamQL settings at all. They run WolfcamQL with its own settings
  folder in the app's data folder, starting from copies of your configs each time, so clips keep your look and
  your own files are only ever read. (Before, a render swapped your settings for its own and put yours back
  afterwards; if the app closed or crashed mid-render, an old copy could later be put back over changes you'd made
  since.) Captures are now made in the app's data folder, so it needs the free disk space there.
- If an older version left a copy of your settings behind, the app repairs it once: it puts back only what a render
  changed (its video settings, and your key binds if they were cleared) and keeps everything else as it is now.
- Settings: "Watch demos in Wolf Whisperer (with its controls)", shown when WolfcamQL is the one inside Wolf
  Whisperer. Watch then opens the demo through Wolf Whisperer, so its controls window comes up too.
- Moments found before 0.10.8 are found again on the next scan (they kept shortened opponent names).
- Event log, Rounds: a "My results" checkbox (on by default) adds, for each round, win or loss and the score after it,
  whether you died, your kills and who, your damage, and highlights: your best burst ("2K in 1.3 s"), Last standing,
  Impressives, and anything the finders spot in that round with your thresholds (a flick rail, a mid-air, an LG
  kill...), even finders you have off. Click a highlight to watch it. A line per round shows your hits, kills and
  death in time, and the rounds can be ordered by damage, kills or highlights. Damage per round comes from the damage
  numbers the game shows over players you hit, which the reader now picks up, so every round has its own (they add
  up to the match's damage).
- Event log, Kills: a line with your result, kills and damage at the start of each round.
- Render window: pressing Render opens a window to choose the video settings before anything is recorded: a preset
  for all the clips (Discord clip, Movie / editing, Sharing, your Settings defaults, or presets of your own), with
  look, resolution, quality, motion blur, Discord limit and frame rate shown and changeable, and a different preset
  for any single clip. "Save as preset…" keeps the current settings under a name of your own (and Delete preset
  removes one). The window starts on the preset you used last. The Settings tab's video settings are the defaults.
  It also has "Show WolfcamQL while it records": on, WolfcamQL's window comes to the front for each clip so you can
  watch it being made; off, Windows may leave it minimized or behind (the video is the same either way).
- Fixed: long clips (like a Last standing round) could end early in the video. When a capture briefly stopped
  growing, the app took WolfcamQL for stuck after 4 seconds and stopped it; at 1440p a long clip is several GB and
  Windows can hold the writes that long. It now waits 30 seconds, and logs why whenever it has to stop WolfcamQL.
  And a video that comes out shorter than its clip (the recording stopped early for any reason) is now marked
  "failed: recording stopped early (31 of 54 s)" instead of done; the short video is kept, to look at or delete.
- "Scan this game" (in a match's window) now scans just that game for highlights, right there: every finder except
  Kills on / Deaths from players, with your settings (even finders you have off), listed with the time, round,
  weapon and opponents, and a watch and save-clip link for each. It no longer takes you to the Scan page.
- Fixed: rail hits on the player in slot 0 of a game weren't counted, and when you were in slot 0 other players'
  rail hits could be counted as yours. This affected Rail kills, rail streaks and the hits-per-victim numbers.
- Watching a round now stops when the round ends, not when the next one starts.

## 0.10.8
- Much faster scans: about 3x faster than 0.10.7 with every finder on (300 demos: 42 s before, about 14 s now), with the
  same moments.
  - Scanning reads each demo once. The Rust reader now also gives the kill feed, chat and game info, and does UDT's
    mid-air and flick-rail searches itself (identical results to UDT's on 1,200 demos), so UDT is no longer used to
    scan. Multi-kill rails come from the kill feed (identical to UDT's search on 1,200 demos).
  - Each worker handles whole demos from start to finish, demos are shared out by size, and weapon stats and rail
    streaks come from the same pass. Thanks to a tester for this part (pull request #1).
- Rail streaks have a "One life" option, on by default: a streak ends when you die or respawn, or a new round
  starts, so it never runs across lives or rounds. Untick it to let only a miss end a streak. (Before, streaks
  ended at a new CA round but could run across deaths in other game types.)
- Opponent names in moments are the players' whole names (UDT kept only the last word of a name with spaces).
- Fixed: games where a round's first death was to the map (a fall, lava, a trap) couldn't be indexed, so they were
  missing from the Matches tab and "Refresh old games" never cleared them. Press Refresh old games once to add them.
  Their event log works too now.
- Delete videos on the Videos tab: a bin icon on each row, or tick several and press Delete selected. Videos go to the
  Recycle Bin, so a mistake can be undone, and their saved demo clips go with them unless you untick "with demo clips".
- Watching a moment from the Moments tab brings WolfcamQL to the front, like the event log's watch links (it opened
  minimized).

## 0.10.7
- Much faster slow finders and weapon stats: a new demo reader written in Rust replaces the Python one. On 150 demos
  it gave exactly the same results, about 20x faster for weapon accuracy and LG/rail kill data and 44x for rail
  streaks. It comes with this update; no new download needed.
- Videos no longer show WolfcamQL's info screen when you Alt+Tab to the WolfcamQL window while it records: key binds
  are switched off during a render (WolfcamQL binds Alt to its info screen). Your binds come back when it ends.
- Renders and watching use WolfcamQL's real home folder, so a plain WolfcamQL install (settings in
  %APPDATA%\wolfcamql) gets its own settings, not a blank setup.
- "My look" includes your autoexec.cfg, also after Wolf Whisperer's settings, and your own cgamepostinit.cfg runs
  during renders. Both are put back exactly as they were afterwards.

## 0.10.6
- About 4× faster indexing and scanning with the usual finders: UDT now reads demos in several worker processes at once (as many as Settings → CPU use allows) instead of one.
- Event log: a search box filters kills, chat and rounds by any words (names, weapons, messages, round numbers).
- WolfcamQL comes to the front when you watch a demo, a part or a clip, instead of opening behind or minimized.

## 0.10.5
- WolfcamQL closes by itself when a demo or clip you opened to watch has finished.
- Fixed: rendering with a freshly installed WolfcamQL failed with FileNotFoundError (no videos folder yet). Thanks to the first tester for the report and the fix.
- The log has a Copy log button, and text in it can be selected (it used to be redrawn every second).

## 0.10.4
- Matches: search any player from your indexed games (names, old names or SteamID) and see every game they were in.
- Game details: **Event log** with Kills, Chat and Rounds tabs; **Watch demo** opens the game in WolfcamQL with your own settings.
- Cut your own demo clip by game time (From / To) or by rounds, from the event log: watch just that part, or save it to the demo-clips folder for Wolf Whisperer.
- Scans that only look for Kills on players / Deaths from players now read only the demos those players are in.
- Settings: sections fold open and closed; Save, Run setup again, Check for updates and Quit sit together at the bottom.

## 0.10.3
- Settings → Check for updates. The app also looks for updates every hour while open (it used to be once every 6 hours).

## 0.10.2
- Weapon accuracy now matches the game: a rail through two players, or a rocket splashing two, counts as one hit, as in Quake Live. Use "Refresh old games" on the Matches tab to re-count games already indexed (no full re-read).
- Accuracy percentages drop the decimal like the in-game scoreboard (54.5% shows as 54%).
- A game's details fit on screen: scoreboard image beside the weapon table, stats in one compact row.
- New Settings → Video → CPU use (Light / Balanced / Full; Balanced by default). Slow finders, indexing, WolfcamQL and FFmpeg all run at below-normal priority so the PC stays responsive.
- Renders check for free disk space first; a stuck FFmpeg encode is stopped after an hour.

## 0.10.1
- The window opens sized to your screen (up to 1480 × 1180), centred, so the Scan tab fits without scrolling on most screens.
- Running from source now uses the same data folder as the exe (%LOCALAPPDATA%\QL Highlights), so both see the same scans and stats.
- Always uses the UDT that comes with the app.

## 0.10.0
First public release.

- Setup wizard: finds your Quake Live demos and SteamID, Wolf Whisperer / WolfcamQL and FFmpeg; downloads WolfcamQL and FFmpeg from their official releases if you need them.
- Opens in its own window; closing it quits the app (after a running scan or render finishes).
- Kills on players and Deaths from players each have their own player list; known players can have alt SteamIDs.
- Matches tab: scoreboards, stats, accuracy by weapon and map, map win rates, rivals with +/−, paging.
- Updates are offered inside the app, signed and checked before they're installed.
