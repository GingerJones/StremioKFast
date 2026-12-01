**StremioK Fast** is a performance fork of [StremioK](https://github.com/Kepler75/StremioK) by Kepler75, based on **StremioK {VERSION}**. It installs as a separate app next to the official StremioK.

## Install
1. Download **`{WGT}`** below.
2. Install it with **Apps2Samsung**'s custom .wgt option, which signs it with your Samsung certificate. Tizen Studio works too.
3. It has its own settings, so bring your addons in with *Settings › Content › Addons › Import addons from your Stremio account*.

## What's different from StremioK
- **Faster seeking:** new Buffer choices **Fast (2 s)**, the default, and **Fastest (1 s)**, plus an optional **Wait after a jump before playing** (100–2000 ms).
- **Debrid links play straight from the debrid server.** StremioK's relay is used only when a title needs it (a saved Audio delay or a second subtitle), and Torrentio's redirect is followed once before opening.
- **Recap & intro:** **[Skip Recap + Intro] [Skip Recap]**, offered every time you enter a segment, with no flicker after skipping.
- **After a long pause:** it buffers while still paused as soon as you're back, and plays only when ready, so no jump forward. Optional **go back 1–10 s**.
- *Leave out other subtitle tracks* defaults to **Never**.

All the new settings are in *Settings › Playback › Seeking & buffering*. Full details, and the log lines that confirm each change, are in [docs/FAST.md](https://github.com/GingerJones/StremioKFast/blob/main/docs/FAST.md).

Built automatically by this repository's Release workflow (`python3 tools/build_wgt.py`) from this release's commit.
