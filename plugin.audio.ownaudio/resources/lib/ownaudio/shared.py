"""State the menus, the background service and the Now playing screen hand
each other through Kodi's home window, which all of them can read."""
import json

import xbmcgui

RESOLVED = "ownaudio.resolved"
NOW = "ownaudio.now"            # what's playing, for the Now playing screen
SLEEP = "ownaudio.sleep_until"  # epoch seconds, or empty
SLEEP_END = "ownaudio.sleep_end"  # "1": stop when the current item ends
NP_OPEN = "ownaudio.np_open"
KEEP = 50


def _home():
    return xbmcgui.Window(10000)


def get(key):
    return _home().getProperty(key)


def set(key, value):  # noqa: A001 — mirrors Kodi's own naming
    _home().setProperty(key, value)


def remember(url, meta):
    """What a stream URL is, so the service knows what Kodi is playing."""
    try:
        items = json.loads(get(RESOLVED) or "[]")
    except ValueError:
        items = []
    items = [i for i in items if i.get("url") != url][-(KEEP - 1):]
    items.append(dict(meta, url=url))
    set(RESOLVED, json.dumps(items))


def lookup(url):
    try:
        items = json.loads(get(RESOLVED) or "[]")
    except ValueError:
        return None
    return next((i for i in reversed(items) if i.get("url") == url), None)
