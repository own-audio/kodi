"""Who has signed in on this Kodi, with their session tokens. One file in the
add-on's data folder, shared by the menus and the background service."""
import contextlib
import json
import os
import time
import uuid

import xbmcaddon
import xbmcvfs

ADDON_ID = "plugin.audio.ownaudio"


def data_dir():
    path = xbmcvfs.translatePath("special://profile/addon_data/%s/" % ADDON_ID)
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


def _path():
    return os.path.join(data_dir(), "profiles.json")


def load():
    try:
        with open(_path()) as f:
            return json.load(f)
    except (IOError, OSError, ValueError):
        return []


def save(profiles):
    tmp = "%s.%s.tmp" % (_path(), uuid.uuid4().hex[:8])
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(profiles, f, indent=2)
    os.replace(tmp, _path())


def get(pid):
    return next((p for p in load() if p.get("id") == pid), None)


def add(profile):
    """Adds or replaces the same person on the same server."""
    with lock():
        rest = [p for p in load()
                if not (p["server"] == profile["server"] and p["user_id"] == profile["user_id"])]
        profile["id"] = uuid.uuid4().hex[:12]
        save(rest + [profile])
    return profile


def update(pid, **fields):
    """Callers already hold lock()."""
    profiles = load()
    for p in profiles:
        if p.get("id") == pid:
            p.update(fields)
    save(profiles)


def remove(pid):
    with lock():
        save([p for p in load() if p.get("id") != pid])


@contextlib.contextmanager
def lock(timeout=20):
    """A lock file shared by every add-on process. A refresh token works once,
    so two processes refreshing the same session at the same time would sign
    the device out; this makes them take turns."""
    path = os.path.join(data_dir(), "profiles.lock")
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except OSError:
            try:
                if time.time() - os.path.getmtime(path) > 30:  # left by a crash
                    os.remove(path)
                    continue
            except OSError:
                continue
            if time.time() > deadline:
                raise RuntimeError("profiles are locked")
            time.sleep(0.1)
    try:
        yield
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def addon():
    return xbmcaddon.Addon(ADDON_ID)
