QL HIGHLIGHTS {VERSION}

Finds your best moments in Quake Live demos (multi-kill rails, rail streaks, frag runs, Impressive rounds, mid-airs,
kills on friends...), shows your match stats and rivals, and turns moments into video clips. Free. Your demos, settings
and videos stay on your PC.

START
1. Unzip the whole folder somewhere permanent (for example Documents\QL Highlights). Keep QL Highlights.exe next to
   its _internal folder.
2. Double-click "QL Highlights.exe". Windows may warn that the app is from an unknown publisher, because it is not
   signed: choose More info, then Run anyway.
3. The app opens in your web browser (on this PC only, at 127.0.0.1). The first time, a short setup finds your
   Quake Live demos and SteamID, and checks the tools for making videos.

WHAT IT NEEDS
- Quake Live, installed through Steam. Its demos are what the app reads; its maps and models are what videos are made with.
- For videos only:
  WolfcamQL, which plays a demo and records it. If you use Wolf Whisperer, its WolfcamQL is found and used, with your look.
           Otherwise setup can download WolfcamQL from its official page (github.com/brugal/wolfcamql) for you.
  FFmpeg, which turns the recording into an MP4. Setup can download the official Windows build
           (github.com/BtbN/FFmpeg-Builds), checked against its published checksum.
  WolfcamQL-Fast (optional), which renders about twice as fast without opening a window. The app offers it once it's
           set up: a 27 MB download from this app's own GitHub releases, checked against a fixed checksum. Your own
           WolfcamQL is still needed for its game files and is never changed.
  Downloads go into the app's own folder (see below); nothing is installed into Windows.

USING IT
Scan      Pick which demos (Today, Last week, Last 3 months... or pick demos by hand) and what to look for, then Scan.
Moments   What the scan found. Filter and sort them, preview one, tick several and press Render.
Scans     Every scan you ran, with its settings and results, to open again without scanning.
Videos    Every clip you made.
Matches   Your games with scoreboards, stats, accuracy by weapon and map, and rivals. Press "Index new demos" once;
          after that only new demos are read.
Settings  Players you know (with their alt accounts), clip length, video style, tools. "Run setup again" is here too.

QUITTING
Settings > Quit QL Highlights. It also quits by itself 15 minutes after its page was closed, unless it is still busy.

WHERE THINGS ARE
Settings, saved scans and caches:  %LOCALAPPDATA%\QL Highlights   (tools it downloaded are in its tools folder)
Videos:                            Videos\Wolfcam\highlights, unless you choose another folder
Problems: %LOCALAPPDATA%\QL Highlights\app.log has details.
To remove the app, delete its folder and %LOCALAPPDATA%\QL Highlights.

See THIRD-PARTY-NOTICES.txt for the software it uses.
