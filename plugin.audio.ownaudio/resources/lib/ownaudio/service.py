"""Runs for as long as Kodi does.

Follows playback of own.audio items: saves where you are in an audiobook or a
podcast episode, reports what was played like the other apps, runs the sleep
timer and opens the Now playing screen.
"""
import datetime
import json
import threading
import time
import uuid

import xbmc

from . import api, nowplaying, profiles, shared

SAVE_EVERY = 30
# Kodi reports "stopped" before it starts the next item on "next"; a stop is
# only real if nothing has started this many seconds later.
STOP_GRACE = 2
PLAY_KIND = {"music": "track", "audiobook": "book", "podcast": "episode"}
# own.audio's words for why a play ended; Kodi's errors have none.
ENDED = {"ended": "completed", "skipped": "skipped", "stopped": "stopped"}


def log(msg, level=xbmc.LOGINFO):
    xbmc.log("own.audio service: %s" % msg, level)


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


_clients = {}


def client(pid):
    if pid not in _clients:
        _clients[pid] = api.Client(pid)
    return _clients[pid]


# --- playback ------------------------------------------------------------------

class Tracker(xbmc.Player):
    def __init__(self):
        super(Tracker, self).__init__()
        self.cur = None
        self.stopped_at = None
        self.stop_requested = False
        self.lock = threading.Lock()

    # Kodi's callbacks
    def onAVStarted(self):
        with self.lock:
            had_item = self.cur is not None
            # Moving on inside a queue: Kodi sends no "ended" for the item
            # before, so where it got to tells a finished one from a skipped one.
            done = bool(self.cur) and self._done(False)
            self._finish("ended" if done else "skipped", ended=done)
            self.stopped_at = None
            self.stop_requested = False
            if had_item and shared.get(shared.SLEEP_END) == "1":
                # Sleep timer set to "end of this one": the next one doesn't start.
                shared.set(shared.SLEEP_END, "")
                self.stop_requested = True
                self.stop()
                return
            try:
                playing = self.getPlayingFile()
            except RuntimeError:
                return
            meta = shared.lookup(playing)
            if not meta:
                shared.set(shared.NOW, "")
                return
            if self.stop_requested:
                return
            self.cur = dict(meta, started=now_iso(), listened=0.0, last=None, saved_at=time.time(),
                            position=0.0, session=uuid.uuid4().hex)
            shared.set(shared.NOW, json.dumps({k: meta.get(k) for k in ("kind", "cover", "context", "chapters")}))
            if meta.get("seek"):
                try:
                    self.seekTime(float(meta["seek"]))
                except RuntimeError:  # stopped again before it got going
                    pass
            log("playing %s %s" % (meta["kind"], meta["id"]))
        if profiles.addon().getSettingBool("open_nowplaying"):
            open_nowplaying()

    def onPlayBackPaused(self):
        with self.lock:
            self._save()

    def onPlayBackStopped(self):
        with self.lock:
            if self.cur:
                self.stopped_at = time.time()
            else:
                clear_now()

    def onPlayBackEnded(self):
        with self.lock:
            self.stopped_at = None
            self._finish("ended", ended=True)
        clear_now()

    def onPlayBackError(self):
        with self.lock:
            self._finish("error")

    # called every second by the service loop
    def tick(self):
        with self.lock:
            if self.stopped_at and time.time() - self.stopped_at >= STOP_GRACE:
                self.stopped_at = None
                self._finish("stopped")
                clear_now()
                return
            if not self.cur or not self.isPlayingAudio():
                return
            until = shared.get(shared.SLEEP)
            if until and time.time() >= float(until):
                shared.set(shared.SLEEP, "")
                self._save()
                self.pause()
                log("sleep timer: paused")
                return
            # Kodi's own full-screen music view, opened for one of ours,
            # becomes the own.audio screen.
            if (xbmc.getCondVisibility("Window.IsActive(visualisation)")
                    and shared.get(shared.NP_OPEN) != "1"):
                replace_visualisation()
            try:
                t = self.getTime()
            except RuntimeError:
                return
            last = self.cur["last"]
            if last is not None and 0 < t - last <= 3:
                self.cur["listened"] += t - last
            self.cur["last"] = t
            self.cur["position"] = t
            if time.time() - self.cur["saved_at"] >= SAVE_EVERY:
                self._save()

    # --- own.audio -------------------------------------------------------------
    def _done(self, ended):
        cur = self.cur
        duration = cur.get("duration") or 0
        if ended:
            return True
        return bool(duration) and (cur["position"] >= duration * 0.97 or duration - cur["position"] < 20)

    def _save(self, ended=False):
        cur = self.cur
        if not cur or cur["kind"] == "music":
            return
        cur["saved_at"] = time.time()
        done = self._done(ended)
        try:
            c = client(cur["pid"])
            if cur["kind"] == "podcast":
                c.save_episode_progress(cur["id"], 0 if done else cur["position"], done)
            else:
                # A finished part moves on to the next one; only the last part
                # finishes the book.
                position = (cur.get("duration") or cur["position"]) if done else cur["position"]
                c.save_book_progress(cur["id"], cur["part"], position, done and cur.get("last_part", True))
        except Exception as e:  # noqa: BLE001
            log("saving progress failed: %r" % e, xbmc.LOGWARNING)

    def _finish(self, reason, ended=False):
        cur = self.cur
        if not cur:
            return
        self._save(ended=ended or (reason == "skipped" and self._done(False)))
        if cur["listened"] >= 5:
            try:
                client(cur["pid"]).report_play({
                    "client_id": cur["session"], "kind": PLAY_KIND[cur["kind"]], "id": cur["id"],
                    "file_id": cur.get("part"), "started_at": cur["started"], "ended_at": now_iso(),
                    "listened_ms": int(cur["listened"] * 1000), "speed": 1.0,
                    "device_kind": api.DEVICE_KIND,
                    "ended_reason": "completed" if ended else ENDED.get(reason),
                })
            except Exception as e:  # noqa: BLE001
                log("reporting the session failed: %r" % e, xbmc.LOGWARNING)
        self.cur = None


def clear_now():
    shared.set(shared.NOW, "")
    shared.set(shared.SLEEP, "")
    shared.set(shared.SLEEP_END, "")


def replace_visualisation():
    """Closes Kodi's full-screen music view, then opens ours. "Back" is sent to
    that window by id: sent to whatever is on top, it would close our own
    screen as soon as it opened, and the two would keep swapping."""
    xbmc.executebuiltin("Action(Back,12006)")
    monitor = xbmc.Monitor()
    for _ in range(20):
        if not xbmc.getCondVisibility("Window.IsActive(visualisation)"):
            break
        if monitor.waitForAbort(0.1):
            return
    else:
        return  # it didn't close; leave Kodi's view alone rather than loop
    open_nowplaying()


def open_nowplaying():
    if shared.get(shared.NP_OPEN) != "1":
        threading.Thread(target=nowplaying.show, daemon=True).start()


def run():
    monitor = xbmc.Monitor()
    tracker = Tracker()
    while not monitor.abortRequested():
        if monitor.waitForAbort(1):
            break
        tracker.tick()
    with tracker.lock:
        tracker._finish("stopped")
