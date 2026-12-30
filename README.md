# QL Highlights

Finds your best moments in **Quake Live** demos and turns them into video clips — and shows your match stats, accuracy by weapon and map, and rivals, from your own demos.

**[Download the latest release](../../releases/latest)** · Windows 10/11 · free · everything stays on your PC

## What it does

- **Scan** your demos for moments: kills on (or deaths from) players you pick, frag runs, Clan Arena rounds with many Impressives, mid-airs, multi-kill rails, flick rails, rail streaks, LG kills with burst accuracy, rail kills with hits on the victim.
- **Moments**: filter, sort, preview in WolfcamQL, and render the ones you like to MP4 — Discord-sized, standard, or high quality for editing.
- **Scans**: every scan is saved with its settings and results, to reopen without scanning again.
- **Matches**: every game with its end-of-match scoreboard screenshot, your stats, accuracy trends (by weapon), weapons by map, map win rates, and rivals (who you kill most, who kills you most), grouped by SteamID so name changes and alt accounts count as one player.

## Getting started

1. Download `QL_Highlights_<version>.zip` from [Releases](../../releases/latest) and unzip it somewhere permanent.
2. Run **QL Highlights.exe** (Windows may warn about an unknown publisher: *More info → Run anyway*).
3. The setup wizard finds your Quake Live demos and SteamID, and checks the tools for making videos. It can download WolfcamQL and FFmpeg from their official GitHub releases. If you use [Wolf Whisperer](http://www.wolfwhisperer.net), its WolfcamQL and your look are used.
4. The app then offers **WolfcamQL-Fast** ([TenckHitomi/wolfcamql-fast](https://github.com/TenckHitomi/wolfcamql-fast), GPL-2.0), which renders clips about twice as fast without a window. It's built from a reviewed commit by this repository's GitHub Actions and downloaded from this repository's releases, with its source beside it.

Updates are offered inside the app.

## Requirements

- Quake Live installed through Steam (its demos are what the app reads; its maps and models are what videos are made with).
- For videos: [WolfcamQL](https://github.com/brugal/wolfcamql) and [FFmpeg](https://github.com/BtbN/FFmpeg-Builds) — the setup wizard can fetch both.

## Running from source

```
cd QL-Highlights
python app.py            # Python 3.11+, Pillow for screenshot previews
```

Settings, scans and caches live in `%LOCALAPPDATA%\QL Highlights`, whether run from source or as the exe.

## Building and releasing

```
python packaging\build.py      # -> packaging\dist\QL Highlights\ and QL_Highlights_<version>.zip
python packaging\release.py    # build, sign the update, tag v<version>, publish a GitHub release
```

`build.py` refuses to package if any string in the code holds a local path, SteamID or player name.

## Credits

- [UberDemoTools (UDT)](https://github.com/mightycow/uberdemotools) by myT reads the demos (GPL; `udt/UDT.dll` is UDT 1.3.1 x64).
- [WolfcamQL](https://github.com/brugal/wolfcamql) by brugal plays and records them.
- [FFmpeg](https://ffmpeg.org) encodes the videos.

QL Highlights is a fan-made tool, not affiliated with id Software or Bethesda. Licensed under the GNU GPL v3 (see `LICENSE`).
