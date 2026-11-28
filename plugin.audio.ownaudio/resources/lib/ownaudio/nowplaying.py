"""own.audio's Now playing screen (skins/Default/1080i/script-ownaudio-nowplaying.xml).

The labels that change on their own (title, times, progress) come straight
from Kodi's player; this class fills in what Kodi doesn't know: the cover from
own.audio, the chapter you're in, the sleep timer and what each button does."""
import json
import threading
import time

import xbmc
import xbmcgui

from . import profiles, shared

PREV, BACK, PLAY, FWD, NEXT, CHAPTERS, SPEED, SLEEP = 101, 102, 103, 104, 105, 106, 107, 108
CLOSE = (9, 10, 13, 92)  # parent dir, previous menu, stop, back
SLEEP_CHOICES = (0, 15, 30, 45, 60, 90)


def L(sid):
    return profiles.addon().getLocalizedString(sid)


def clock(secs):
    secs = int(secs or 0)
    h, m, s = secs // 3600, secs % 3600 // 60, secs % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def chapter_at(chapters, t):
    current = None
    for n, ch in enumerate(chapters):
        if ch["start"] <= t + 0.5:
            current = n
    return current


def hints():
    return {PREV: L(30080), BACK: L(30081), PLAY: L(30082), FWD: L(30083), NEXT: L(30084),
            CHAPTERS: L(30054), SPEED: L(30085), SLEEP: L(30086)}


class NowPlaying(xbmcgui.WindowXMLDialog):
    # Kodi focuses the first button before onInit runs, so anything onFocus
    # needs has to exist before then.
    hints = {}
    player = None

    def onInit(self):
        self.player = xbmc.Player()
        self.running = True
        self.hints = hints()
        self.refresh()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        monitor = xbmc.Monitor()
        idle = 0
        while self.running and not monitor.abortRequested():
            # Between two tracks Kodi plays nothing for a moment; only a
            # longer silence means playback is over.
            idle = 0 if self.player.isPlayingAudio() else idle + 1
            if idle > 6:
                self.running = False
                self.close()
                return
            if not idle:
                self.refresh()
            monitor.waitForAbort(0.5)

    def now(self):
        try:
            return json.loads(shared.get(shared.NOW) or "{}")
        except ValueError:
            return {}

    def refresh(self):
        now = self.now()
        self.setProperty("kind", now.get("kind", "music"))
        self.setProperty("cover", now.get("cover", ""))
        self.setProperty("context", now.get("context", ""))
        chapters = now.get("chapters") or []
        self.setProperty("has_chapters", "1" if len(chapters) > 1 else "")
        chapter = ""
        if chapters and self.player.isPlayingAudio():
            try:
                n = chapter_at(chapters, self.player.getTime())
            except RuntimeError:
                n = None
            if n is not None:
                chapter = "%s · %d / %d" % (chapters[n]["title"], n + 1, len(chapters))
        self.setProperty("chapter", chapter)
        until = float(shared.get(shared.SLEEP) or 0)
        left = until - time.time()
        self.setProperty("sleep_label", L(30087) % max(1, int(left // 60 + 1)) if until and left > 0 else "")
        up_next = xbmc.getInfoLabel("MusicPlayer.offset(1).Title")
        self.setProperty("up_next", (L(30088) % up_next) if up_next else "")
        focused = self.getFocusId()
        self.setProperty("hint", self.hints.get(focused, ""))

    # --- remote ----------------------------------------------------------------
    def onAction(self, action):
        if self.player is None:
            return
        aid = action.getId()
        if aid in CLOSE:
            self.running = False
            self.close()
            return
        if aid in (77, 78):  # fast forward / rewind keys
            self.skip(30 if aid == 77 else -15)
        self.refresh()

    def onClick(self, cid):
        p = self.player
        if cid == PLAY:
            p.pause()
        elif cid == PREV:
            if self.now().get("kind") != "music" and self.chapter_jump(-1):
                pass
            elif p.getTime() > 3:
                p.seekTime(0)
            else:
                p.playprevious()
        elif cid == NEXT:
            if self.now().get("kind") != "music" and self.chapter_jump(1):
                pass
            else:
                p.playnext()
        elif cid == BACK:
            self.skip(-15)
        elif cid == FWD:
            self.skip(30)
        elif cid == CHAPTERS:
            self.pick_chapter()
        elif cid == SPEED:
            self.pick_speed()
        elif cid == SLEEP:
            self.pick_sleep()
        self.refresh()

    def onFocus(self, cid):
        self.setProperty("hint", (self.hints or hints()).get(cid, ""))

    # --- helpers ---------------------------------------------------------------
    def skip(self, secs):
        try:
            t = self.player.getTime()
            total = self.player.getTotalTime()
        except RuntimeError:
            return
        self.player.seekTime(max(0.0, min(total - 1, t + secs)))

    def chapter_jump(self, step):
        """Previous / next chapter inside the file, when there is one to go to."""
        chapters = self.now().get("chapters") or []
        if len(chapters) < 2:
            return False
        t = self.player.getTime()
        n = chapter_at(chapters, t)
        if n is None:
            return False
        if step < 0:
            # Like a CD player: back to this chapter's start, unless we're at it.
            target = n if t - chapters[n]["start"] > 3 or n == 0 else n - 1
        else:
            target = n + 1
        if not 0 <= target < len(chapters):
            return False
        self.player.seekTime(chapters[target]["start"])
        return True

    def pick_chapter(self):
        chapters = self.now().get("chapters") or []
        if not chapters:
            return
        try:
            current = chapter_at(chapters, self.player.getTime()) or 0
        except RuntimeError:
            current = 0
        labels = ["%s   %s" % (clock(ch["start"]), ch["title"]) for ch in chapters]
        n = xbmcgui.Dialog().select(L(30054), labels, preselect=current)
        if n >= 0:
            self.player.seekTime(chapters[n]["start"])

    def pick_speed(self):
        # Kodi changes tempo in steps; this walks it there and shows where it is.
        n = xbmcgui.Dialog().select(L(30085), [L(30089), L(30090)])
        if n >= 0:
            xbmc.executebuiltin("PlayerControl(%s)" % ("TempoDown" if n == 0 else "TempoUp"))

    def pick_sleep(self):
        labels = [L(30091)] + [L(30092) % m for m in SLEEP_CHOICES[1:]] + [L(30093)]
        n = xbmcgui.Dialog().select(L(30086), labels)
        if n < 0:
            return
        if n == 0:
            shared.set(shared.SLEEP, "")
            shared.set(shared.SLEEP_END, "")
        elif n == len(labels) - 1:
            shared.set(shared.SLEEP, "")
            shared.set(shared.SLEEP_END, "1")  # stop when this track, part or episode ends
        else:
            shared.set(shared.SLEEP, str(time.time() + SLEEP_CHOICES[n] * 60))
            shared.set(shared.SLEEP_END, "")


def show():
    """Opens the screen unless it's already up; blocks while it's shown."""
    if shared.get(shared.NP_OPEN) == "1" or not xbmc.Player().isPlayingAudio():
        return
    shared.set(shared.NP_OPEN, "1")
    try:
        win = NowPlaying("script-ownaudio-nowplaying.xml", profiles.addon().getAddonInfo("path"),
                         "Default", "1080i")
        win.doModal()
        del win
    finally:
        shared.set(shared.NP_OPEN, "")
