# StremioK Fast: what's changed and why

StremioK Fast is [StremioK](https://github.com/Kepler75/StremioK) with a small set of changes
focused on debrid streams on newer Samsung TVs. Every change is marked `StremioK Fast` in the
code. `tools/apply_fast_patch.py` holds the same changes as exact text edits, so they can be
re-applied to any new StremioK release.

## 1. Seeking

**Buffer › Fast (2 s)**, the default, and **Fastest (1 s)**
(*Settings › Playback › Seeking & buffering › Buffer*). Before playing again after a seek, the
TV's player waits until it has this many seconds loaded. StremioK only offered the TV's own
default or more. 2 s is what made seeks feel instant in testing. Use 1 s to experiment, and go
back to Fast or Normal if seeks stutter.

**Debrid links play directly.** StremioK can send a file through its background relay (a Node
service on the TV) to trim subtitle tracks, reorder audio, add a second subtitle or delay audio.
Every seek then goes through that middleman. Debrid links (Real-Debrid, AllDebrid, Premiumize,
TorBox, Debrid-Link, and addon `/resolve/` or `/playback/` links) are played straight from the
debrid server, unless the title needs the relay.

*Settings › Playback › Seeking & buffering › Debrid links through StremioK's service*:

| Choice | What happens |
|---|---|
| **When a title needs it** (default) | Direct, unless the title has a saved *Audio delay*, you've turned on a *second subtitle*, or *Leave out other subtitle tracks* applies. Then that title uses the relay from the start |
| **Not at the start** | Always starts direct, which is fastest. A saved Audio delay or second subtitle isn't applied at the start |
| **Always** | StremioK's own behaviour |

With any choice, changing *Audio delay* or picking a built-in *second subtitle* while watching
reopens that playback through the relay at the same spot. Holding OK on a source and choosing
*Play through StremioK's service* uses the relay for that one playback.

**Addon redirects followed once.** Torrentio's links (`…/resolve/realdebrid/…`) redirect to the
real Real-Debrid file. StremioK Fast follows the redirect once, stopping as soon as the headers
arrive so nothing is downloaded, and opens the final link. The TV's player then talks to
Real-Debrid directly instead of going via Torrentio. Log line:
`Fast: the addon's link led to …real-debrid.com, opened directly`. If it's missing, the TV
didn't allow the lookup, and the original link was played as before.

**Leave out other subtitle tracks** defaults to **Never**. On 2019+ TVs StremioK's default
("After a jump") read the file's headers and reopened it through the relay on the first seek.

**Wait after a jump before playing** (new; Off by default; 100–2000 ms). For every jump (seek,
skip or scrub) a playing video is paused, sent to the new place, and played again that many ms
after the TV reports it has landed. A jump made during the wait restarts it. A video you had
paused stays paused.

## 2. Recap & intro skipping

StremioK showed each prompt once per episode, for 9 seconds, using only the first recap and
first intro. Right after a skip the TV still reports the old time for a moment, so prompts
could flash back up, and a segment's end counted as inside it.

StremioK Fast:
- **[Skip Recap + Intro] [Skip Recap]** when a recap is followed by an intro (the intro starting
  within 20 s of the recap's end). Left/Right choose and OK skips. With just one part, a single
  button. If a longer bit of the show (a cold open) sits between them, the first button only
  skips the recap, and Skip Intro comes up when the intro starts.
- Offered again **whenever you play or jump into** a segment. Back hides it until you leave or
  jump in again.
- Every recap and intro segment in the skip data is used, and the last half second of a segment
  doesn't count as inside it.
- The old time the TV reports right after a skip is ignored until it lands, so no flicker.
- *Settings › Playback › Skipping*'s automatic skip still counts down on the first button.

Skip times come from StremioK's sources (TheIntroDB and others). An episode with no data still
has no button.

## 3. Resuming after a long pause

StremioK jumps to the paused spot when you press play after 20 s or more paused (a workaround
for a 2021 TV whose player could jump ahead). That jump empties what the TV had loaded, so it
buffers while it should be playing, and its clock running on makes it jump forward.

**After a long pause** (new):
- **Buffer while paused, play when ready** (default). As soon as you're back (any remote key,
  the app focused again, or a return from the background), it's sent to the paused spot while
  still paused, so the TV loads in the background. Play waits, still paused, until loading is
  done, then plays from exactly there. Press play twice to start at once. Log lines:
  `Fast: buffering at … while paused`, then `Fast: ready to play after … ms`.
- **Play straight on (no reload)**: carries on from what the TV has. A jump ahead the TV makes
  on its own is still taken back by StremioK.
- **Reload at the same place (StremioK's own).**

**After a long pause, go back** (new; Off by default; 1–10 s). Resumes that many seconds before
where you paused, with any of the choices above. Coming back a second time without playing
counts from the same pause, so it doesn't rewind further.

The TV's screensaver is still allowed while paused. On OLED TVs, a frozen frame with no
screensaver risks burn-in.

## 4. A separate app

Tizen package `StremKFst1` (StremioK: `StremioK01`), name "StremioK Fast", widget id
`http://stremiok.tizen/StremioKFast`, background service port **8097** (StremioK uses 8099,
and 8098 under TizenBrew). Both apps can be installed and run side by side, each with its own
settings and data.

## Building

```
python3 tools/build_wgt.py          # dist/StremioKFast-<version>.wgt
```

Install it with Apps2Samsung's custom .wgt option, or with Tizen Studio.

## Releasing

The **Release** workflow (`.github/workflows/release.yml`) builds the `.wgt` and publishes it as a
GitHub release, with notes from `.github/release-notes.md`. The release's tag is created on the
commit it was built from. It runs when:

- **`.github/RELEASE` changes on `main`.** The file holds the tag to publish, e.g.
  `v2.4.16-fast.2`. Edit it, commit, push.
- **A version tag is pushed** (`git tag v2.4.16-fast.2 && git push origin v2.4.16-fast.2`).
- **You run it from the Actions tab** (*Release › Run workflow*). The tag defaults to the one in
  `.github/RELEASE`.

Publishing a tag that already has a release replaces its `.wgt` and notes.

GitHub turns Actions off on forks until you enable them once in the **Actions** tab.

## Updating from upstream StremioK

**In this repository (git):**
```
git remote add upstream https://github.com/Kepler75/StremioK.git   # once
git fetch upstream --tags
git merge v2.4.17                                                  # the new release's tag
```
Conflicts, if any, are limited to the lines marked `StremioK Fast`.

**Or from a clean upstream release:**
```
python3 tools/apply_fast_patch.py --tag v2.4.17
```
This clones that StremioK release, applies the changes and builds the .wgt. If StremioK changed
a place a change relies on, it stops and names it instead of building something half-patched.
