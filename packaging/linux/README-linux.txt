QL Highlights for Linux
=======================

Finds your best moments in Quake Live demos (multi-kills, rail streaks, frag runs, kills on friends...) and shows
your match stats.

Scanning, Moments, Matches, the event log and demo clips work straight away. Making videos (Render, Watch,
Preview) uses WolfcamQL-Fast, which QL Highlights offers to download: one download into the app's own folder, with
nothing to install on your system and no password. It brings its own SDL2, FreeType and OpenAL, and FFmpeg comes
with it unless your system already has one. It needs Quake Live installed through Steam (its game files are read
from there, never changed). Settings → Tools says if anything is still missing. Videos are encoded on the GPU where
FFmpeg can (NVIDIA through NVENC, AMD and Intel through VAAPI or Vulkan; the downloaded FFmpeg brings
its own libva), else with x264. If the GPU isn't used, the render log names the driver part to install.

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
