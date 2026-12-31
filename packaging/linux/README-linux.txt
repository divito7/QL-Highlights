QL Highlights for Linux
=======================

Finds your best moments in Quake Live demos (multi-kills, rail streaks, frag runs, kills on friends...) and shows
your match stats.

Scanning, Moments, Matches, the event log and demo clips work straight away. Making videos (Render, Watch,
Preview) uses WolfcamQL-Fast, which QL Highlights offers to download (8 MB, Settings → Tools), and needs:
- Quake Live installed through Steam (its game files are read from there, never changed),
- SDL2, FreeType, OpenAL and FFmpeg from your package manager:
    Debian/Ubuntu: sudo apt install libsdl2-2.0-0 libfreetype6 libopenal1 ffmpeg
    Fedora:        sudo dnf install SDL2 freetype openal-soft ffmpeg
    Arch:          sudo pacman -S sdl2 freetype2 openal ffmpeg
Settings → Tools says what's still missing. Videos are encoded on the GPU where FFmpeg can (NVIDIA through NVENC,
AMD and Intel through VAAPI), else with x264.

Start
-----
1. Unpack this folder anywhere you like, for example in your home folder.
2. Run ./ql-highlights.sh (or double-click it and choose "Run").
3. Optional: ./ql-highlights.sh --install-menu adds QL Highlights to your application menu.

It needs Python 3.10 or newer (most Linux versions have it), and for its window Google Chrome, Chromium, Microsoft
Edge or Brave; without one of those it opens in your default browser. Folder pickers use zenity or kdialog.

Your demos: Quake Live runs through Steam's Proton; QL Highlights finds Steam (also the Flatpak version) and the
demos in Quake Live's folder by itself.

Updates
-------
QL Highlights checks for updates and installs them itself (signed by the release key, like on Windows). Only when a
release says so do you need this full download again.

Your settings, scans and index are in ~/.local/share/QL Highlights.

Source and licenses: https://github.com/divito7/QL-Highlights (GPL-3.0). UberDemoTools (libUDT.so) is GPL-2.0 by myT,
built unchanged from its source; see THIRD-PARTY-NOTICES.txt. WolfcamQL-Fast (GPL-2.0, by TenckHitomi, a fork of
brugal's WolfcamQL) is downloaded separately, with its source beside it on the same release.
