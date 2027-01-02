# QL Highlights

Finds your best moments in **Quake Live** demos and turns them into video clips. It also shows your match stats, accuracy by weapon and map, round-by-round results and rivals, all from your own demos.

**[Download the latest release](../../releases/latest)** · Windows 10/11 and Linux · free · everything stays on your PC

## What it does

- **Scan** your demos for moments, with settings per game mode (Clan Arena, Duel, Freeze Tag):
  - kills on, or deaths from, players you pick, and your kills with the weapons you pick;
  - frag runs and kills per round;
  - Clan Arena rounds with many Impressives, and Last standing (winning a round as the last one alive);
  - mid-airs, multi-kill rails, flick rails and rail streaks;
  - LG kills with burst accuracy, and rail kills with hits on the victim;
  - pixel rails (rail kills on a player mostly behind a wall) and direct rocket hits.

  Save the finders and players you use often as profiles and load them from a list.
- **Moments**: filter, sort, preview, and render the ones you like to MP4. The render window asks which preset to use for each clip: Discord-sized, Sharing, Movie / editing, or presets of your own, with FOV and what shows on screen (HUD, gun, crosshair, chat, frag messages and more).
- **Videos**: play your clips inside the app, open the game they came from, or render one again with other settings, starting or ending it earlier or later.
- **Matches**: every game with its end-of-match scoreboard and your stats, plus:
  - highlight badges and filters;
  - a round-by-round view with your damage and kills;
  - an event log;
  - accuracy trends by weapon, weapons by map and map win rates;
  - progress against the period before (or your games before), with green and red arrows;
  - rivals (who you kill most, who kills you most), grouped by SteamID so name changes and alt accounts count as one player;
  - head-to-head with any player: your record against them and as teammates, kills, K/D and scores.

  Any game makes a share card (a picture for Discord) with your stats and highlights.

  From any game you can watch it, save part of it as its own demo, or render a round or a highlight.
- **Scans**: every scan is saved with its settings and results, to reopen without scanning again.

Renders use **WolfcamQL-Fast** ([TenckHitomi/wolfcamql-fast](https://github.com/TenckHitomi/wolfcamql-fast), GPL-2.0) when it's installed. It draws the game without a window and pipes each frame straight into FFmpeg, about twice as fast as recording with WolfcamQL. Videos are encoded on the GPU where FFmpeg can (AMD, NVIDIA or Intel), and otherwise with x264.

## Getting started on Windows

1. Download `QL_Highlights_<version>.zip` from [Releases](../../releases/latest) and unzip it somewhere permanent.
2. Run **QL Highlights.exe**. Windows may warn about an unknown publisher: choose *More info → Run anyway*.
3. The setup wizard finds your Quake Live demos and SteamID, and checks the tools for making videos. It can download WolfcamQL and FFmpeg from their official GitHub releases. If you use [Wolf Whisperer](http://www.wolfwhisperer.net), its WolfcamQL and your look are used, and your WolfcamQL settings are never changed.
4. The app then offers WolfcamQL-Fast, for faster renders without a window.

## Getting started on Linux

1. Download `QL_Highlights_<version>_linux.tar.gz` from [Releases](../../releases/latest) and unpack it anywhere, for example in your home folder.
2. Run `./ql-highlights.sh`. To add it to your application menu, run `./ql-highlights.sh --install-menu`.
3. The setup wizard finds Steam (native, Flatpak or Snap), Quake Live under Proton, and your demos.

Scanning, Moments, Matches and demo clips work straight away. To make videos (Render, Watch, Preview), accept the app's offer to download WolfcamQL-Fast. It's one download into the app's own folder, with nothing to install on your system and no password:

- WolfcamQL-Fast for Linux brings its own SDL2, FreeType and OpenAL;
- FFmpeg ([BtbN's static build](https://github.com/BtbN/FFmpeg-Builds)) comes with it, unless your system already has one.

Settings → Tools says if anything is still missing, with the command for your distribution. On Linux, videos are encoded on the GPU with NVENC for NVIDIA, VAAPI for AMD and Intel, or Vulkan video where the driver supports it; the app tests each and uses the first that works, else x264. The downloaded FFmpeg comes with its own up-to-date libva, so AMD and Intel GPUs work on Ubuntu 22.04/24.04 and Debian 12 too. If the GPU still isn't used, the render log says which driver part to install (usually Mesa's VA-API driver for AMD, or intel-media-driver for Intel).

Linux support is new: if something doesn't work, the reason is in `~/.local/share/QL Highlights/app.log`. Please [open an issue](../../issues) with it.

## Requirements

- Quake Live installed through Steam. Its demos are what the app reads, and its maps and models are what videos are made with.
- **Windows 10/11.** For videos: [WolfcamQL](https://github.com/brugal/wolfcamql) and [FFmpeg](https://github.com/BtbN/FFmpeg-Builds). The setup wizard can fetch both.
- **Linux** (x86-64, glibc 2.35 or newer: Ubuntu 22.04, Debian 12, Fedora 36, Arch and later): Python 3.10+. For its window it uses Chrome, Chromium, Edge or Brave, and otherwise your default browser. Folder pickers use zenity or kdialog. For videos, a working OpenGL driver, which every desktop has.

## Updates

The app checks for updates and installs them itself on both Windows and Linux. Each update is signed with this project's release key and checked before it's used. A full download is only needed when a release says so.

## Your data

Settings, scans, the demo index and caches are kept in:

- Windows: `%LOCALAPPDATA%\QL Highlights`
- Linux: `~/.local/share/QL Highlights`

That's the same whether the app runs from source or from a download. Nothing is uploaded anywhere. Downloads (updates and tools) come only from GitHub, and each is checked against a pinned checksum or signature.

## Running from source

```
cd QL-Highlights
python app.py            # Python 3.11+ on Windows (3.10+ on Linux); Pillow is optional, for screenshot thumbnails
```

The fast demo reader is a small Rust library in `qlhdemo/`, built with `cargo build --release`. Without it, a slower Python reader is used.

## Building and releasing

```
python packaging\build.py      # Windows: packaging\dist\QL Highlights\ and QL_Highlights_<version>.zip
python packaging\release.py    # builds, signs the updates, tags v<version> and publishes a GitHub release
```

- `release.py` also builds the Linux download and its signed update when `packaging/linux/libs` holds the Linux libraries.
  - To make the libraries, run `packaging/linux/build_libs.sh` on Ubuntu 22.04, or the **Linux libraries** workflow from the Actions tab. It builds UDT and the demo reader from source.
- WolfcamQL-Fast is built by the **Build WolfcamQL-Fast** workflow (Windows and Linux) from a pinned, reviewed commit. It's published on its own pre-release, with its source beside it.
- `build.py` and `release.py` refuse to package if any string in the code holds a local path, SteamID or player name.

## Credits

- [UberDemoTools (UDT)](https://github.com/mightycow/uberdemotools) by myT reads the demos (GPL-2.0). The download includes UDT 1.3.1: `UDT.dll` on Windows, and `libUDT.so` built from its source on Linux.
- [WolfcamQL](https://github.com/brugal/wolfcamql) by brugal plays and records them, and [WolfcamQL-Fast](https://github.com/TenckHitomi/wolfcamql-fast) by TenckHitomi renders them faster (both GPL-2.0).
- [FFmpeg](https://ffmpeg.org) encodes the videos, and [OpenAL Soft](https://github.com/kcat/openal-soft) records their sound.

QL Highlights is a fan-made tool, not affiliated with id Software or Bethesda. Licensed under the GNU GPL v3 (see `LICENSE`).
