#!/usr/bin/env python3
"""
Apply the StremioK Fast changes to a clean StremioK release (MIT, github.com/Kepler75/StremioK)
and build the .wgt. StremioK Fast installs next to the official StremioK.

Usage:
  python3 tools/apply_fast_patch.py                 # clone the latest release tag and build
  python3 tools/apply_fast_patch.py --tag v2.4.16   # a specific release
  python3 tools/apply_fast_patch.py --src ./StremioK  # an existing checkout (left untouched)

Output: dist/StremioKFast-<version>.wgt (in the repository root)  (install with Apps2Samsung's custom .wgt option)

Every change is an exact text replacement. If StremioK changed one of those places, the script
stops and names the edit that no longer fits, instead of building something half-patched.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

REPO = 'https://github.com/Kepler75/StremioK.git'
NEW_PKG = 'StremKFst1'          # Tizen package ids are exactly 10 letters/digits
NEW_NAME = 'StremioK Fast'
NEW_PORT = '8097'               # official StremioK's service uses 8099 (8098 under TizenBrew)
PACKAGE_FILES = ['config.xml', 'index.html', 'tizenbrew.html', 'icon.png', 'css', 'js', 'service',
                 'LICENSE', 'README.md', 'CHANGELOG.md']

# ---------------------------------------------------------------------------------------------
# The changes: (file, old text, new text, how many times old must appear)
# ---------------------------------------------------------------------------------------------
FAST_HELPERS = r'''    // ---------- StremioK Fast ----------
    // Debrid links play straight from the debrid service, not through StremioK's relay, unless
    // the title needs it (Settings › Playback › Seeking & buffering › Debrid links through
    // StremioK's service): When needed (the default) — a saved Audio delay, a second subtitle,
    // other subtitle tracks left out; Not at the start; or Always (StremioK's own). Hold OK on a
    // source › Play through StremioK's service: that one playback through it. And an addon's
    // redirect link (Torrentio's /resolve/…) is followed once before opening, so the TV's player
    // talks to the debrid server directly on every seek.
    var FAST_DIRECT = /real-debrid\.com|rdeb\.io|alldebrid|premiumize|torbox|debrid-link|\/resolve\/|\/playback\//i;
    var FAST_REDIRECT = /\/resolve\/|\/playback\//i;
    function fastDebrid(ctx) { return !!(ctx && !ctx.viaService && FAST_DIRECT.test('' + (ctx.url || ''))); }
    function fastRelayMode() { var m = P.playerCfg().debridRelay; return m === 'never' || m === 'always' ? m : 'needed'; }
    // Played directly (true), or through the relay as StremioK would (false).
    function fastDirect(ctx) {
        if (!fastDebrid(ctx)) { return false; }
        var mode = fastRelayMode();
        if (mode === 'always') { return false; }
        if (mode === 'never') { return true; }
        return !(ctx._delay || ctx._sub2 >= 0 || ctx._blank);   // (needed: a feature this title uses)
    }
    // The file's tracks not read before it opens (they're only read for a second subtitle).
    function fastNoRead(ctx) { return fastDebrid(ctx) && fastRelayMode() === 'never'; }
    function fastResolvable(ctx) {
        return !!(ctx && !ctx.viaService && !ctx.localFile && !ctx.yt && !ctx.trailer && !S.isLive &&
            /^https?:\/\//i.test('' + (ctx.url || '')) && FAST_REDIRECT.test('' + (ctx.url || '')));
    }
    function fastResolve(ctx) {
        var url = ctx.url;
        return new Promise(function (resolve) {
            var xhr = new XMLHttpRequest(), done = false;
            function finish(to) {
                if (done) { return; }
                done = true;
                try { xhr.abort(); } catch (e) {}
                if (to && to !== url && /^https?:\/\//i.test(to)) {
                    ctx._fastFor = url; ctx._fastUrl = to;
                    U.log('player', 'Fast: the addon\'s link led to ' + (ctx.private ? 'the source' : hostOf(to)) + ', opened directly');
                }
                resolve();
            }
            try {
                xhr.open('GET', url, true);
                xhr.timeout = 8000;
                xhr.onreadystatechange = function () {   // (headers in: where the redirects ended; no data fetched)
                    if (xhr.readyState >= 2) { finish(xhr.status > 0 && xhr.status < 400 ? xhr.responseURL : null); }
                };
                xhr.onerror = function () { finish(null); };
                xhr.ontimeout = function () { finish(null); };
                xhr.send();
            } catch (e) { finish(null); }
        });
    }
    function fastUrl(url) { var c = S.ctx; return c && c._fastFor === url && c._fastUrl ? c._fastUrl : url; }

'''

FAST_SEEK = r'''    // ---------- StremioK Fast: wait after a jump ----------
    // (Settings › Playback › Seeking & buffering › Wait after a jump before playing) Off: as
    // StremioK. Otherwise a playing video is paused, sent to the new place, and played again that
    // many ms after the TV says the jump is done. A jump made during the wait starts it over; a
    // video you had paused stays paused.
    var _fastWait = null;
    function fastSeek(ms, st) {
        var wait = +P.playerCfg().jumpDelay || 0;
        var resume = st === 'PLAYING' || !!(_fastWait && _fastWait.resume);
        if (_fastWait && _fastWait.timer) { clearTimeout(_fastWait.timer); }
        _fastWait = null;
        if (!wait || !resume) { try { avplay.seekTo(ms); } catch (e) { /* non-fatal */ } return; }
        var tok = _playToken, job = _fastWait = { resume: true, timer: null, started: false };
        try { avplay.pause(); } catch (e0) {}
        function landed() {
            if (_fastWait !== job || job.started) { return; }
            job.started = true;
            if (job.timer) { clearTimeout(job.timer); }
            job.timer = setTimeout(function () {
                if (_fastWait !== job) { return; }
                _fastWait = null;
                if (S.active && tok === _playToken) { try { avplay.play(); } catch (e1) {} }
            }, wait);
        }
        job.timer = setTimeout(landed, 6000);   // (the TV never said: played anyway)
        try { avplay.seekTo(ms, landed, landed); } catch (e2) { landed(); }
    }

'''

FAST_LONG_PAUSE = r'''    // ---------- StremioK Fast: after a long pause ----------
    // (Settings › Playback › Seeking & buffering › After a long pause) StremioK sets a video
    // paused for LONG_PAUSE_MS or more again at the paused place as you press play (a 2021 TV's
    // player could jump ahead there): that empties what the TV had, so it buffers while it should
    // be playing, and its clock running on makes it jump forward.
    // Buffer while paused (the default here): as soon as you're back — any key, the app focused,
    // back from the background — it's set again at the paused place while still paused, so the
    // TV fills up in the background. Play waits (still paused) until that's done, then plays from
    // exactly there; play again while it waits to play at once anyway.
    // Or: straight on from what the TV has, or StremioK's own. Any of them can go back a few
    // seconds first (After a long pause, go back: 0–10 s), from where it was paused.
    var _fastPre = null;   // { tok, state: 'buffering' | 'ready', at, start, saw, wantPlay, from, to }
    // Where to play from after a long pause: LONG_BACK seconds before where it was paused (a
    // second buffering after another long wait counts from the same pause, not again further back).
    function fastBackTarget() {
        var back = +P.playerCfg().longBack || 0, p = _fastPre;
        var from = (p && p.tok === _playToken && p.to != null && Math.abs(S.cur - p.to) < 0.5) ? p.from : S.cur;
        return { from: from, to: Math.max(0, from - back), back: back };
    }
    function fastPrebuffer(force, wantPlay) {
        if (P.playerCfg().longPause !== 'buffer') { return false; }
        if (!useAV || !S.active || S.isLive || S.behind || !S.playStarted || !isPaused() || !(S.cur > 0)) { return false; }
        if (!force && !(_pausedSince && Date.now() - _pausedSince >= LONG_PAUSE_MS)) { return false; }
        var p = _fastPre;
        if (p && p.tok === _playToken && (p.state === 'buffering' || Date.now() - p.at < LONG_PAUSE_MS)) {
            if (wantPlay) { p.wantPlay = true; }
            return true;   // (under way, or done a moment ago)
        }
        var bt = fastBackTarget();
        var job = _fastPre = { tok: _playToken, state: 'buffering', at: Date.now(), start: Date.now(), saw: false, wantPlay: !!wantPlay, from: bt.from, to: bt.to };
        U.log('player', 'Fast: buffering at ' + U.fmtTime(bt.to) + (bt.back ? ' (' + bt.back + ' s back)' : '') + ' while paused');
        S.cur = bt.to;
        _asked = { to: bt.to, at: Date.now() };   // (a jump asked for: not taken back)
        renderOSD();
        var acked = false;
        function onAck() {
            if (acked) { return; }
            acked = true;
            // (no buffering reported soon after: it has what it needs)
            setTimeout(function () { if (_fastPre === job && job.state === 'buffering' && !job.saw && !S.buffering) { fastPreDone(); } }, 1500);
        }
        try { avplay.seekTo(Math.floor(bt.to * 1000), onAck, onAck); } catch (e) { onAck(); }
        setTimeout(function () { if (_fastPre === job && job.state === 'buffering') { U.log('player', 'Fast: still buffering after 20 s, going on'); fastPreDone(true); } }, 20000);
        return true;
    }
    function fastPreBuffering() { if (_fastPre && _fastPre.state === 'buffering') { _fastPre.saw = true; } }
    function fastPreDone(force) {
        var job = _fastPre;
        if (!job || job.state !== 'buffering' || job.tok !== _playToken || (S.buffering && !force)) { return; }
        job.state = 'ready'; job.at = Date.now();
        U.log('player', 'Fast: ready to play after ' + (Date.now() - job.start) + ' ms' + (job.saw ? '' : ' (nothing to buffer)'));
        if (job.wantPlay) { job.wantPlay = false; if (S.active && isPaused()) { spinner(false); play_(); } }
        else if (S.active && !S.buffering) { spinner(false); }
    }
    // From play_: 'wait' keeps it paused for now (it plays once ready: fastPreDone).
    function fastLongPause() {
        var mode = P.playerCfg().longPause, p = _fastPre;
        if (mode === 'buffer') {
            if (p && p.tok === _playToken) {
                if (p.state === 'ready') { _fastPre = null; return; }                    // (buffered while paused: plays at once)
                if (p.wantPlay) { _fastPre = null; U.log('player', 'Fast: played before it was ready (asked twice)'); return; }
            }
            if (fastPrebuffer(true, true)) { spinner(true, U.t('Buffering…')); return 'wait'; }
            return;
        }
        var bt = fastBackTarget();
        if (mode === 'on' && !bt.back) { U.log('player', 'Fast: after a long pause, playing straight on from ' + U.fmtTime(S.cur)); return; }
        if (mode === 'same' && !bt.back) { doAVSeek(S.cur, 0); return; }   // (StremioK's own)
        S.cur = bt.to;
        _asked = { to: bt.to, at: Date.now() };   // (a jump asked for: not taken back)
        U.log('player', 'Fast: after a long pause, ' + bt.back + ' s back to ' + U.fmtTime(bt.to));
        doAVSeek(bt.to, 0);
        renderOSD();
    }

'''

FAST_OPENING = r'''    // ---------- StremioK Fast: recap & intro ----------
    // Every recap and intro segment (not only the first); a segment's last half second isn't
    // "inside" it (landing at its end doesn't bring a prompt back); the prompt offered again
    // whenever you play or jump into one (not once a playback); and none for a moment after a
    // skip, while the TV still reports the old time. Recap and intro close together
    // (FAST_JOIN_SECS apart at most) get one button for both, with "this part" beside it.
    var FAST_JOIN_SECS = 20, _fastSeg = null;
    function fastOpeningReset() { _fastSeg = { key: null, lastT: -1, quietUntil: 0, quietTo: -1 }; }
    fastOpeningReset();
    function fastSkipped(to) { _fastSeg.quietUntil = Date.now() + 4000; _fastSeg.quietTo = to; _fastSeg.key = null; }
    function fastOpeningParts() {
        var parts = [];
        ['recap', 'intro'].forEach(function (k) {
            ((_segments && _segments[k]) || []).forEach(function (g) {
                var a = g && g.start != null ? g.start : 0;
                if (g && g.end != null && g.end > a + 1) { parts.push({ type: k, start: a, end: g.end }); }
            });
        });
        parts.sort(function (x, y) { return x.start - y.start; });
        return parts;
    }
    function fastOpening(t) {
        var st = _fastSeg, i;
        var jumped = st.lastT >= 0 && Math.abs(t - st.lastT) > 3;
        st.lastT = t;
        if (st.quietTo >= 0) {   // (just skipped: the TV can still report the old time for a moment)
            if (t >= st.quietTo - 1) { st.quietTo = -1; }                  // (landed: over)
            else if (Date.now() < st.quietUntil) { return true; }
            else { st.quietTo = -1; }
        }
        var parts = fastOpeningParts(), cur = null;
        for (i = 0; i < parts.length; i++) { if (t >= parts[i].start && t < parts[i].end - 0.5) { cur = parts[i]; break; } }
        if (!cur) { if (st.key) { st.key = null; P.hideOpening(); } return false; }
        var key = cur.type + '@' + cur.start;
        if (key === st.key && !jumped) { return true; }   // (offered already for this part, or dismissed)
        st.key = key;
        var end = cur.end, kinds = {};
        kinds[cur.type] = true;
        for (i = 0; i < parts.length; i++) {   // (the recap/intro that follow on from it: chained)
            if (parts[i].start > cur.start && parts[i].start <= end + FAST_JOIN_SECS) { end = Math.max(end, parts[i].end); kinds[parts[i].type] = true; }
        }
        P.showOpening(cur, end, !!(kinds.recap && kinds.intro));
        return true;
    }

'''

FAST_PROMPT = r'''    // ---------- StremioK Fast: recap & intro prompt ----------
    // [Skip Recap + Intro] [Skip Recap]: the first button skips everything that follows on, the
    // one beside it just this part. One button when there's only this part. LEFT / RIGHT choose,
    // OK skips, BACK hides it (it comes back when you jump into a segment). Skipping on its own
    // (Settings › Playback › Skipping) counts down on the first button.
    function showOpening(cur, end, both) {
        var here = cur.type === 'recap' ? U.t('Skip Recap') : U.t('Skip Intro');
        var buttons = [], target = end > cur.end + 0.5 ? end : cur.end;
        function jump(to) { return function () { hideSkip(); P.fastSkipped(to); seekTo(to); }; }
        if (target > cur.end) {
            buttons.push({ label: both ? U.t('Skip Recap + Intro') : U.t('Skip All'), run: jump(target) });
            buttons.push({ label: here, run: jump(cur.end) });
        } else {
            buttons.push({ label: here, run: jump(cur.end) });
        }
        hideSkip();
        var auto = autoSkipSecs();
        if (auto) {
            var base = buttons[0].label;
            buttons[0].label = base + ' · ' + auto;
            if (buttons.length === 1) { buttons.push({ label: U.t('Cancel'), run: function () { hideSkip(); } }); }
            _skip = { type: 'opening', buttons: buttons, idx: 0, timer: null, countdown: { secs: auto, from: S.cur, seg: { end: target }, base: base } };
            renderSkip();
            return;
        }
        var me = _skip = { type: 'opening', buttons: buttons, idx: 0, timer: null };
        me.timer = setTimeout(function () { if (_skip === me) { hideSkip(); } }, 10000);
        renderSkip();
    }
    function hideOpening() { if (_skip && _skip.type === 'opening') { hideSkip(); } }

'''

EDITS = [
    # --- a separate app: its own id, name, services and port, so it installs next to StremioK ---
    ('config.xml', 'id="http://stremiok.tizen/StremioKTizen"', 'id="http://stremiok.tizen/StremioKFast"', 1),
    ('config.xml', 'StremioK01', NEW_PKG, 4),
    ('config.xml', '<name>StremioK</name>', '<name>%s</name>' % NEW_NAME, 1),
    ('service/index.js', '/apps_rw/StremioK01/data', '/apps_rw/%s/data' % NEW_PKG, 1),
    ('service/index.js', 'var PORT = UNDER_TIZENBREW ? 8098 : 8099;', 'var PORT = UNDER_TIZENBREW ? 8098 : %s;' % NEW_PORT, 1),
    ('service/preview.js', '/opt/usr/apps/StremioK01/data', '/opt/usr/apps/%s/data' % NEW_PKG, 1),
    ('js/hubpreview.js', "'StremioK01.service'", "'%s.service'" % NEW_PKG, 1),
    ('js/ytplay.js', "var PORT = MODE === 'tizenbrew' ? 8098 : 8099;", "var PORT = MODE === 'tizenbrew' ? 8098 : %s;" % NEW_PORT, 1),
    ('js/youtube.js', '|| 8099)', '|| %s)' % NEW_PORT, 1),

    # --- Buffer: a "Fast" choice (2 s to start, 2 s after a seek), the default here ---
    ('js/player-core.js', 'var BUFFERS = { more: [8, 10], most: [15, 20] };',
     'var BUFFERS = { fastest: [1, 1], fast: [2, 2], more: [8, 10], most: [15, 20] };', 1),
    ('js/player-store.js', "buffer: d.buffer === 'more' || d.buffer === 'most' ? d.buffer : 'normal',",
     "buffer: d.buffer === 'fastest' || d.buffer === 'normal' || d.buffer === 'more' || d.buffer === 'most' ? d.buffer : 'fast',\n"
     "            jumpDelay: JUMP_DELAYS.indexOf(+d.jumpDelay) !== -1 ? +d.jumpDelay : 0,   // (StremioK Fast: ms paused after a jump)\n"
     "            longPause: LONG_PAUSES.indexOf(d.longPause) !== -1 ? d.longPause : 'buffer',   // (StremioK Fast: play after a long pause)\n"
     "            longBack: +d.longBack >= 0 && +d.longBack <= 10 ? Math.round(+d.longBack) : 0,   // (StremioK Fast: seconds back after a long pause)\n"
     "            debridRelay: d.debridRelay === 'never' || d.debridRelay === 'always' ? d.debridRelay : 'needed',   // (StremioK Fast: debrid links through the service)", 1),
    ('js/player-store.js', '    var SEEK_STEPS = [5, 10, 15, 30];',
     '    var SEEK_STEPS = [5, 10, 15, 30];\n    var JUMP_DELAYS = [0, 100, 250, 500, 750, 1000, 1500, 2000];   // (StremioK Fast)\n'
     "    var LONG_PAUSES = ['buffer', 'on', 'same'];   // (StremioK Fast)", 1),

    # --- Settings › Seeking & buffering: the new Buffer choices and "Wait after a jump" ---
    ('js/view-settings.js',
     "return { seek: '' + c.seek, buffer: c.buffer, reconnect: c.reconnect, hls: c.hls, fileInfo: c.fileInfo, blank: c.blank }; },",
     "return { seek: '' + c.seek, buffer: c.buffer, jumpDelay: '' + c.jumpDelay, longPause: c.longPause, longBack: '' + c.longBack, debridRelay: c.debridRelay, reconnect: c.reconnect, hls: c.hls, fileInfo: c.fileInfo, blank: c.blank }; },", 1),
    ('js/view-settings.js',
     "Player.setPlayerCfg({ seek: +cfg.seek || 10, buffer: cfg.buffer, reconnect: cfg.reconnect,",
     "Player.setPlayerCfg({ seek: +cfg.seek || 10, buffer: cfg.buffer, jumpDelay: +cfg.jumpDelay || 0, longPause: cfg.longPause, longBack: +cfg.longBack || 0, debridRelay: cfg.debridRelay, reconnect: cfg.reconnect,", 1),
    ('js/view-settings.js',
     "        wrap.appendChild(subPickRow(U.t('Buffer'), [['normal', U.t('Normal (the TV’s own)')], ['more', U.t('More')], ['most', U.t('Most')]], 'buffer', store));\n",
     "        wrap.appendChild(subPickRow(U.t('Buffer'), [['fastest', U.t('Fastest (1 s)')], ['fast', U.t('Fast (2 s)')], ['normal', U.t('Normal (the TV’s own)')], ['more', U.t('More')], ['most', U.t('Most')]], 'buffer', store));\n"
     "        wrap.appendChild(subPickRow(U.t('Wait after a jump before playing'), [['0', U.t('Off (play at once)')], ['100', '100 ms'], ['250', '250 ms'], ['500', '500 ms'], ['750', '750 ms'], ['1000', '1000 ms'], ['1500', '1500 ms'], ['2000', '2000 ms']], 'jumpDelay', store));   // (StremioK Fast)\n"
     "        wrap.appendChild(subPickRow(U.t('After a long pause'), [['buffer', U.t('Buffer while paused, play when ready')], ['on', U.t('Play straight on (no reload)')], ['same', U.t('Reload at the same place (StremioK’s own)')]], 'longPause', store));   // (StremioK Fast)\n"
     "        wrap.appendChild(subPickRow(U.t('After a long pause, go back'), [['0', U.t('Off (exactly where it paused)')], ['1', '1 s'], ['2', '2 s'], ['3', '3 s'], ['4', '4 s'], ['5', '5 s'], ['6', '6 s'], ['7', '7 s'], ['8', '8 s'], ['9', '9 s'], ['10', '10 s']], 'longBack', store));   // (StremioK Fast)\n"
     "        wrap.appendChild(subPickRow(U.t('Debrid links through StremioK’s service'), [['needed', U.t('When a title needs it (Audio delay, second subtitle)')], ['never', U.t('Not at the start (fastest; change them while watching)')], ['always', U.t('Always (StremioK’s own)')]], 'debridRelay', store));   // (StremioK Fast)\n", 1),

    # --- No "Reading the file's headers…" + reopen on the first jump: Leave out other subtitle tracks
    #     defaults to Never on 2019+ TVs (still selectable in Settings) ---
    ('js/player-store.js', ": oldPlayer() ? 'many' : 'jump',", ": oldPlayer() ? 'many' : 'never',", 1),

    # --- Debrid links: through the relay only when the title needs it (or as set) ---
    ('js/player-core.js', '    function fileViaService(ctx) {\n',
     FAST_HELPERS + '    function fileViaService(ctx) {\n        if (fastDirect(ctx)) { return false; }   // (StremioK Fast)\n', 1),
    ('js/player-core.js', '        if (!sub2Wanted(ctx) && !audioWanted(ctx)) { then(); return; }',
     '        if ((!sub2Wanted(ctx) && !audioWanted(ctx)) || fastNoRead(ctx)) { then(); return; }', 1),

    # --- An addon's redirect followed once before opening; the player opens the final link ---
    ('js/player-core.js',
     "            go = function () { prep.then(function () { if (S.ctx === ctx && S.active) { plain(); } }, function () { if (S.ctx === ctx && S.active) { plain(); } }); };\n        }\n",
     "            go = function () { prep.then(function () { if (S.ctx === ctx && S.active) { plain(); } }, function () { if (S.ctx === ctx && S.active) { plain(); } }); };\n        }\n"
     "        if (fastResolvable(ctx)) {   // (StremioK Fast)\n"
     "            var unresolved = go;\n"
     "            go = function () { fastResolve(ctx).then(function () { if (S.ctx === ctx && S.active && !ctx._gaveUp) { unresolved(); } }); };\n"
     "        }\n", 1),
    ('js/player-core.js', '            avplay.open(url);\n', '            avplay.open(fastUrl(url));   // (StremioK Fast: the resolved link)\n', 1),
    # --- Wait after a jump: paused while it seeks, played again N ms after the seek completes ---
    ('js/player-core.js', '    // Seek only when AVPlay is in a seekable state; retry briefly otherwise.\n    function doAVSeek(',
     FAST_SEEK + '    // Seek only when AVPlay is in a seekable state; retry briefly otherwise.\n    function doAVSeek(', 1),
    ('js/player-core.js', '            try { avplay.seekTo(Math.floor(targetSec * 1000)); } catch (e2) { /* non-fatal */ }',
     '            fastSeek(Math.floor(targetSec * 1000), st);   // (StremioK Fast)', 1),

    # --- After a long pause: straight on from the TV's buffer (or a little back), not a reload in place ---
    ('js/player-core.js', '    function play_() {\n', FAST_LONG_PAUSE + '    function play_() {\n', 1),
    ('js/player-core.js',
     'if (_pausedSince && Date.now() - _pausedSince >= LONG_PAUSE_MS && !S.isLive && S.cur > 0) { doAVSeek(S.cur, 0); }',
     'if (_pausedSince && Date.now() - _pausedSince >= LONG_PAUSE_MS && !S.isLive && S.cur > 0) { if (fastLongPause() === \'wait\') { return; } }   // (StremioK Fast)', 1),
    ('js/player-core.js', "S.buffering = true; spinner(true, S.playStarted ? U.t('Buffering…') : undefined);",
     "S.buffering = true; spinner(true, S.playStarted ? U.t('Buffering…') : undefined); fastPreBuffering();   // (StremioK Fast)", 1),
    ('js/player-core.js', 'if (S.pendingSeek != null) { var pt = S.pendingSeek; S.pendingSeek = null; doAVSeek(pt, 0); }',
     'if (S.pendingSeek != null) { var pt = S.pendingSeek; S.pendingSeek = null; doAVSeek(pt, 0); }\n                    fastPreDone();   // (StremioK Fast)', 1),
    ('js/player-core.js', "        try { document.addEventListener('visibilitychange', onVisibility, false); } catch (e) {}\n",
     "        try { document.addEventListener('visibilitychange', onVisibility, false); } catch (e) {}\n"
     "        // (StremioK Fast: back at the TV, any key, or the app focused again: a long-paused video starts buffering)\n"
     "        try { document.addEventListener('keydown', function () { fastPrebuffer(false); }, true); window.addEventListener('focus', function () { fastPrebuffer(false); }, false); } catch (e2) {}\n", 1),
    ('js/player-core.js', '        if (bg.paused) { showOSD(true); }   // (paused where you left: OK plays on)',
     '        fastPrebuffer(true);   // (StremioK Fast: buffered again while it waits for you)\n        if (bg.paused) { showOSD(true); }   // (paused where you left: OK plays on)', 1),

    # --- Recap & intro: one prompt for both, "this part" beside it, offered again on every entry ---
    ('js/player-core.js', '    function checkSegments() {\n', FAST_OPENING + '    function checkSegments() {\n', 1),
    ('js/player-core.js',
     "        if (inSeg(_segments.recap, true) && !skipShown('recap')) { showSkip('recap', _segments.recap[0]); return; }\n"
     "        if (inSeg(_segments.intro, true) && !skipShown('intro')) { showSkip('intro', _segments.intro[0]); return; }\n",
     "        if (fastOpening(t)) { return; }   // (StremioK Fast: recap & intro)\n", 1),
    ('js/player-core.js', '_segments = null; _creditsSec = null; _creditsHandled = false; _segmentsFor = null;',
     '_segments = null; _creditsSec = null; _creditsHandled = false; _segmentsFor = null; fastOpeningReset(); _fastPre = null;', 1),
    ('js/player-core.js', '    P.seekTo = seekTo; P.doAVSeek = doAVSeek;',
     '    P.fastSkipped = fastSkipped; P.seekTo = seekTo; P.doAVSeek = doAVSeek;', 1),
    ('js/player-controls.js', '    function autoNextSecs() {\n', FAST_PROMPT + '    function autoNextSecs() {\n', 1),
    ('js/player-controls.js', '            seekTo(cd.seg.end); hideSkip(); return;',
     "            if (_skip.type === 'opening') { P.fastSkipped(cd.seg.end); } seekTo(cd.seg.end); hideSkip(); return;", 1),
    ('js/player-controls.js', 'P.closeControls = closeControls; P.showSkip = showSkip;',
     'P.closeControls = closeControls; P.showOpening = showOpening; P.hideOpening = hideOpening; P.showSkip = showSkip;', 1),
]


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout


def latest_tag():
    out = run(['git', 'ls-remote', '--tags', '--refs', REPO])
    tags = re.findall(r'refs/tags/(v\d+\.\d+\.\d+)$', out, re.M)
    if not tags:
        sys.exit('No release tags found on ' + REPO)
    return max(tags, key=lambda t: tuple(int(x) for x in t[1:].split('.')))


def apply_edits(root):
    problems = []
    for path, old, new, count in EDITS:
        full = os.path.join(root, path)
        with open(full, encoding='utf-8') as f:
            text = f.read()
        found = text.count(old)
        if found != count:
            problems.append('%s: expected %d match(es), found %d for:\n    %s' % (path, count, found, old.strip()[:110]))
            continue
        with open(full, 'w', encoding='utf-8') as f:
            f.write(text.replace(old, new))
    if problems:
        sys.exit('StremioK changed in places this patch relies on. Not built:\n  ' + '\n  '.join(problems))


def package(root, out):
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for item in PACKAGE_FILES:
            src = os.path.join(root, item)
            if os.path.isdir(src):
                for d, _, files in os.walk(src):
                    for name in sorted(files):
                        p = os.path.join(d, name)
                        z.write(p, os.path.relpath(p, root).replace(os.sep, '/'))
            elif os.path.exists(src):
                z.write(src, item)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tag', help='StremioK release tag (default: the latest)')
    ap.add_argument('--src', help='use an existing StremioK checkout instead of cloning')
    ap.add_argument('--keep', help='also copy the patched source tree here (for testing)')
    ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'dist'))
    args = ap.parse_args()

    work = tempfile.mkdtemp(prefix='stremiok-fast-')
    try:
        root = os.path.join(work, 'StremioK')
        if args.src:
            shutil.copytree(args.src, root, ignore=shutil.ignore_patterns('.git'))
        else:
            tag = args.tag or latest_tag()
            print('Cloning StremioK', tag)
            run(['git', 'clone', '-q', '--depth', '1', '--branch', tag, REPO, root])
        version = re.search(r'<widget[^>]*?\sversion="([\d.]+)"', open(os.path.join(root, 'config.xml'), encoding='utf-8').read(), re.S).group(1)
        apply_edits(root)
        os.makedirs(args.out, exist_ok=True)
        out = os.path.join(args.out, 'StremioKFast-%s.wgt' % version)
        package(root, out)
        if args.keep:
            shutil.rmtree(args.keep, ignore_errors=True)
            shutil.copytree(root, args.keep)
        print('Built', out, '(%d changes applied to StremioK %s)' % (len(EDITS), version))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
