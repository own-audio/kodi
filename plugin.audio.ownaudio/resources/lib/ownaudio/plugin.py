"""Kodi calls this once per screen: sys.argv carries the plugin URL, the
handle to answer on, and the query string that says which screen.

The menus follow the web console: Continue listening, Music, Audiobooks,
Podcasts and Search, for whoever was picked on the first screen."""
import random
import sys

try:
    from urllib.parse import parse_qsl, urlencode
except ImportError:  # pragma: no cover
    raise

import requests
import xbmc
import xbmcgui
import xbmcplugin

from . import api, profiles, shared

ADDON = profiles.addon()
BASE = sys.argv[0]
# The URL Kodi called this time, query included.
SELF = BASE + (sys.argv[2] if len(sys.argv) > 2 else "")
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].lstrip("-").isdigit() else -1
PLAYLIST_MUSIC = getattr(xbmc, "PLAYLIST_MUSIC", 0)
FANART = ADDON.getAddonInfo("fanart")
DEFAULT_SERVER = "https://api.own.audio"


def L(sid):
    return ADDON.getLocalizedString(sid)


def url(**params):
    return BASE + "?" + urlencode({k: v for k, v in params.items() if v is not None})


def notify(msg, error=False):
    icon = xbmcgui.NOTIFICATION_ERROR if error else xbmcgui.NOTIFICATION_INFO
    xbmcgui.Dialog().notification("own.audio", msg, icon, 4000)


def error_text(e):
    if isinstance(e, requests.ConnectionError):
        return L(30300)
    if isinstance(e, requests.Timeout):
        return L(30301)
    if isinstance(e, requests.HTTPError):
        return L(30302) % e.response.status_code
    if isinstance(e, api.ApiError):
        return str(e)
    return L(30303)


def close_listing():
    """Actions run without a listing to answer (handle -1); only a folder
    that turned out to be an action needs closing."""
    if HANDLE >= 0:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


def clock(secs):
    secs = int(secs or 0)
    h, m, s = secs // 3600, secs % 3600 // 60, secs % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


# --- building list items -----------------------------------------------------------

class View(object):
    """One screen: collects items and hands them to Kodi."""

    def __init__(self, c, pid, content=None):
        self.c, self.pid, self.items, self.content = c, pid, [], content

    def art(self, cover):
        """own.audio's covers are signed links that need no session and don't
        change, so Kodi's image cache keeps them. Its own ones are asked for at
        a size that suits a TV; a publisher's image is used as it is."""
        if not cover:
            return None
        if cover.startswith(self.c.server + "/api/v2/images/") and "&w=" not in cover:
            return cover + "&w=512"
        return cover

    def _li(self, label, label2="", cover=None, context=None, playable=False, fanart=True):
        li = xbmcgui.ListItem(label, label2, offscreen=True)
        art = {}
        img = self.art(cover)
        if img:
            art.update(thumb=img, icon=img, poster=img)
        # The cover doubles as the backdrop skins show behind a focused item.
        if fanart and (img or FANART):
            art["fanart"] = img or FANART
        if art:
            li.setArt(art)
        if context:
            li.addContextMenuItems(context)
        if playable:
            li.setProperty("IsPlayable", "true")
        return li

    def folder(self, label, target, label2="", cover=None, context=None, info=None):
        li = self._li(label, label2, cover, context)
        if info:
            tag(li, **info)
        self.items.append((target, li, True))
        return li

    def action(self, label, target, cover=None):
        """A row that does something (play all, shuffle) rather than open a list."""
        li = self._li(label, "", cover)
        self.items.append((target, li, False))

    def playable(self, label, target, label2="", cover=None, context=None, info=None):
        li = self._li(label, label2, cover, context, playable=True)
        if info:
            tag(li, **info)
        self.items.append((target, li, False))
        return li

    def track(self, t, n=None):
        title = t.get("title") or "?"
        self.playable(
            title, url(action="track", p=self.pid, id=t["id"], dur=t.get("duration_secs"),
                       cover=t.get("cover")), t.get("artist") or "",
            cover=t.get("cover"),
            info=dict(title=title, artist=t.get("artist"), album=t.get("album"),
                      albumartist=t.get("album_artist"), genre=t.get("genre"),
                      duration=t.get("duration_secs"), track=t.get("track_number") or n,
                      disc=t.get("disc_number"), mediatype="song"),
        )

    def album(self, a):
        name = a.get("album") or "?"
        self.folder(name, url(action="album", p=self.pid, id=a["id"]), a.get("artist") or "",
                    cover=a.get("cover"),
                    info=dict(album=name, artist=a.get("artist"), mediatype="album"))

    def book(self, b, progress=None):
        title = b.get("title") or "?"
        bid = b["id"]
        label2 = b.get("author") or ""
        if progress and not progress.get("completed") and b.get("total_duration_secs"):
            label2 = "%s · %d%%" % (label2, 100 * progress["position_secs"] // b["total_duration_secs"])
        li = self.folder(title, url(action="book", p=self.pid, id=bid), label2,
                         cover=b.get("cover"),
                         info=dict(album=title, artist=b.get("author"), year=b.get("published_year"),
                                   comment=b.get("description"), mediatype="album"))
        if b.get("description"):
            li.setProperty("Album_Description", b["description"])

    def episode(self, e, feed_title=None, feed_image=None):
        title = e.get("title") or "?"
        done = e.get("completed")
        progress = e.get("progress_secs") or 0
        when = (e.get("published_at") or "")[:10]
        label2 = when if e.get("stored", True) else "%s · %s" % (when, L(30074))
        cover = e.get("cover") or feed_image
        if done:
            label2 = "%s · %s" % (when, L(30072))
        elif progress > 30 and e.get("duration_secs"):
            label2 = "%s · %s / %s" % (when, clock(progress), clock(e["duration_secs"]))
        context = [
            (L(30059) if done else L(30058),
             "RunPlugin(%s)" % url(action="mark", p=self.pid, id=e["id"], done=0 if done else 1)),
        ]
        li = self.playable(
            title, url(action="episode", p=self.pid, id=e["id"], dur=e.get("duration_secs"),
                       cover=cover, ft=feed_title), label2,
            cover=cover, context=context,
            info=dict(title=title, album=feed_title, artist=feed_title, duration=e.get("duration_secs"),
                      comment=e.get("description"), playcount=1 if done else 0, mediatype="song"),
        )
        if e.get("description"):
            li.setProperty("Album_Description", e["description"])
        if progress > 30 and not done and e.get("duration_secs"):
            li.setProperty("ResumeTime", str(progress))
            li.setProperty("TotalTime", str(e["duration_secs"]))

    def done(self, cache=False, sort=None):
        if self.content:
            xbmcplugin.setContent(HANDLE, self.content)
        for method in sort or (xbmcplugin.SORT_METHOD_UNSORTED,):
            xbmcplugin.addSortMethod(HANDLE, method)
        xbmcplugin.addDirectoryItems(HANDLE, self.items, len(self.items))
        xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=cache)


def tag(li, **info):
    info = {k: v for k, v in info.items() if v not in (None, "", 0) or k == "playcount"}
    if not hasattr(li, "getMusicInfoTag"):  # Kodi 19
        li.setInfo("music", info)
        return
    t = li.getMusicInfoTag()
    setters = {
        "title": t.setTitle, "artist": t.setArtist, "album": t.setAlbum,
        "albumartist": t.setAlbumArtist, "genre": lambda g: t.setGenres([g]),
        "duration": lambda d: t.setDuration(int(d)), "track": lambda n: t.setTrack(int(n)),
        "disc": lambda n: t.setDisc(int(n)), "year": lambda y: t.setYear(int(y)),
        "comment": t.setComment, "playcount": lambda n: t.setPlayCount(int(n)),
        "mediatype": t.setMediaType,
    }
    for k, v in info.items():
        if k in setters:
            setters[k](v)


SORT_TITLE = (xbmcplugin.SORT_METHOD_UNSORTED, xbmcplugin.SORT_METHOD_TITLE_IGNORE_THE,
              xbmcplugin.SORT_METHOD_ARTIST_IGNORE_THE, xbmcplugin.SORT_METHOD_DURATION)
SORT_LABEL = (xbmcplugin.SORT_METHOD_LABEL_IGNORE_THE, xbmcplugin.SORT_METHOD_UNSORTED)


# --- people ----------------------------------------------------------------------

def root(_):
    items = []
    for p in profiles.load():
        context = [(L(30010), "RunPlugin(%s)" % url(action="remove", p=p["id"]))]
        li = xbmcgui.ListItem(p["name"], p.get("email", ""), offscreen=True)
        li.setArt({"thumb": ADDON.getAddonInfo("icon"), "fanart": FANART})
        li.addContextMenuItems(context)
        items.append((url(action="home", p=p["id"]), li, True))
    li = xbmcgui.ListItem(L(30011), offscreen=True)
    li.setArt({"thumb": "DefaultAddSource.png", "fanart": FANART})
    # An action, not a folder: Kodi gives up on a folder that never lists
    # anything, and the sign-in screen has to stay up for minutes.
    items.append((url(action="add"), li, False))
    xbmcplugin.addDirectoryItems(HANDLE, items, len(items))
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


def add(_):
    server = (ADDON.getSetting("server") or DEFAULT_SERVER).strip().rstrip("/")
    name = ADDON.getSetting("device_name") or "Kodi"
    close_listing()
    from . import link  # the QR code library is only needed here
    try:
        profile = link.sign_in(server, name)
    except Exception as e:  # noqa: BLE001
        xbmc.log("own.audio: sign-in failed: %r" % e, xbmc.LOGERROR)
        notify(error_text(e), error=True)
        return
    if profile:
        profile = profiles.add(profile)
        notify(L(30012) % profile["name"])
        xbmc.executebuiltin("Container.Update(%s,replace)" % url(action="home", p=profile["id"]))


def remove(params):
    p = profiles.get(params["p"])
    if not p or not xbmcgui.Dialog().yesno("own.audio", L(30013) % p["name"]):
        return
    try:
        api.Client(p["id"]).revoke()
    except Exception:  # noqa: BLE001 — removing locally matters more
        pass
    try:
        api.Client(p["id"]).drop_cache()
    except Exception:  # noqa: BLE001
        pass
    profiles.remove(p["id"])
    xbmc.executebuiltin("Container.Refresh")


def home(c, pid, _):
    v = View(c, pid)
    if xbmc.Player().isPlayingAudio() and shared.get(shared.NOW):
        v.action("[B]%s[/B]" % L(30075), url(action="nowplaying"))
        v.items[-1][1].setArt({"thumb": "DefaultMusicPlaylists.png", "fanart": FANART})
    entries = [(30020, "continue", "DefaultInProgressShows.png"), (30021, "music", "DefaultMusicSongs.png"),
               (30022, "audiobooks", "DefaultMusicAlbums.png"), (30023, "podcasts", "DefaultMusicVideos.png"),
               (30024, "search", "DefaultMusicSearch.png")]
    for sid, action, icon in entries:
        li = v.folder(L(sid), url(action=action, p=pid))
        li.setArt({"thumb": icon, "icon": icon, "fanart": FANART})
    v.done()


def continue_listening(c, pid, _):
    v = View(c, pid, "songs")
    for item in c.continue_listening():
        if item.get("kind") == "Episode":
            pos, dur = item.get("position_secs") or 0, item.get("duration_secs")
            v.playable(item["title"] or "?",
                       url(action="episode", p=pid, id=item["id"], resume=1, dur=dur,
                           cover=item.get("cover"), ft=item.get("feed_title")),
                       "%s · %s" % (item.get("feed_title") or "", clock(pos)),
                       cover=item.get("cover"),
                       info=dict(title=item["title"], album=item.get("feed_title"),
                                 duration=dur, mediatype="song"))
        elif item.get("kind") == "Book":
            total = item.get("total_duration_secs")
            pct = " · %d%%" % (100 * item["position_secs"] // total) if total else ""
            v.action(item["title"] or "?", url(action="playbook", p=pid, id=item["id"], resume=1),
                     cover=item.get("cover"))
            v.items[-1][1].setLabel2("%s%s" % (item.get("author") or "", pct))
    v.done()


# --- music -----------------------------------------------------------------------

def music(c, pid, _):
    v = View(c, pid)
    for sid, action in ((30030, "artists"), (30031, "albums"), (30032, "songs"), (30033, "genres"),
                        (30034, "playlists"), (30035, "smart"), (30036, "favourites"),
                        (30037, "recent"), (30038, "random")):
        v.folder(L(sid), url(action=action, p=pid))
    v.done()


def track_list(c, pid, tracks, play_kind, play_id=None, numbered=False, sort=SORT_TITLE):
    v = View(c, pid, "songs")
    if tracks:
        v.action("[B]%s[/B]" % L(30050), url(action="playall", p=pid, kind=play_kind, id=play_id))
        v.action("[B]%s[/B]" % L(30051), url(action="playall", p=pid, kind=play_kind, id=play_id, shuffle=1))
    for n, t in enumerate(tracks):
        v.track(t, n + 1 if numbered else None)
    v.done(sort=sort)


def tracks_for(c, kind, ident):
    if kind == "album":
        return c.album_tracks(ident)
    if kind == "playlist":
        return c.playlist_tracks(ident)
    if kind == "smart":
        return c.smart_playlist_tracks(ident)
    if kind == "genre":
        return c.genre_tracks(ident)
    if kind == "favourites":
        return c.favourite_tracks()
    if kind == "recent":
        return c.recent_tracks(200)
    if kind == "random":
        return c.random_tracks(100)
    if kind == "songs":
        return c.tracks()
    return []


def artists(c, pid, _):
    v = View(c, pid, "artists")
    for a in c.artists():
        v.folder(a.get("artist") or "?", url(action="artist", p=pid, id=a["id"]),
                 cover=a.get("cover"),
                 info=dict(artist=a.get("artist"), mediatype="artist"))
    v.done(sort=SORT_LABEL)


def artist(c, pid, params):
    v = View(c, pid, "albums")
    for a in c.albums(artist_id=params["id"]):
        v.album(a)
    v.done()


def albums(c, pid, _):
    v = View(c, pid, "albums")
    for a in c.albums():
        v.album(a)
    v.done(sort=(xbmcplugin.SORT_METHOD_ALBUM_IGNORE_THE, xbmcplugin.SORT_METHOD_ARTIST_IGNORE_THE,
                 xbmcplugin.SORT_METHOD_UNSORTED))


def album(c, pid, params):
    track_list(c, pid, tracks_for(c, "album", params["id"]), "album", params["id"], numbered=True,
               sort=(xbmcplugin.SORT_METHOD_UNSORTED,))


def songs(c, pid, _):
    track_list(c, pid, tracks_for(c, "songs", None), "songs")


def genres(c, pid, _):
    v = View(c, pid)
    for g in c.genres():
        v.folder(g.get("name") or "?", url(action="genre", p=pid, id=g["id"]))
    v.done(sort=SORT_LABEL)


def genre(c, pid, params):
    track_list(c, pid, tracks_for(c, "genre", params["id"]), "genre", params["id"])


def playlists(c, pid, _):
    v = View(c, pid)
    for pl in c.playlists():
        v.folder(pl.get("name") or "?", url(action="playlist", p=pid, id=pl["id"]),
                 L(30062) % pl.get("track_count", 0), cover=pl.get("cover"))
    v.done()


def playlist(c, pid, params):
    track_list(c, pid, tracks_for(c, "playlist", params["id"]), "playlist", params["id"],
               sort=(xbmcplugin.SORT_METHOD_UNSORTED,))


def smart(c, pid, params):
    if params.get("id"):
        return track_list(c, pid, tracks_for(c, "smart", params["id"]), "smart", params["id"],
                          sort=(xbmcplugin.SORT_METHOD_UNSORTED,))
    v = View(c, pid)
    for s in c.smart_playlists():
        v.folder(s.get("name") or "?", url(action="smart", p=pid, id=s["id"]), s.get("description") or "")
    v.done()


def favourites(c, pid, _):
    track_list(c, pid, tracks_for(c, "favourites", None), "favourites")


def recent(c, pid, _):
    track_list(c, pid, tracks_for(c, "recent", None), "recent", sort=(xbmcplugin.SORT_METHOD_UNSORTED,))


def random_mix(c, pid, _):
    track_list(c, pid, tracks_for(c, "random", None), "random", sort=(xbmcplugin.SORT_METHOD_UNSORTED,))


def track(c, pid, params):
    stream = c.track_stream(params["id"])
    shared.remember(stream, {"pid": pid, "kind": "music", "id": params["id"],
                             "duration": int(params.get("dur") or 0),
                             "cover": View(c, pid).art(params.get("cover")) or "", "context": L(30021)}, src=SELF)
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=stream, offscreen=True))


def playall(c, pid, params):
    close_listing()
    tracks = tracks_for(c, params["kind"], params.get("id"))
    if not tracks:
        return
    if params.get("shuffle"):
        random.shuffle(tracks)
    v = View(c, pid)
    for t in tracks:
        v.track(t)
    play_items(v.items)


def play_items(items, start=0):
    pl = xbmc.PlayList(PLAYLIST_MUSIC)
    pl.clear()
    for target, li, _ in items:
        pl.add(target, li)
    xbmc.Player().play(pl, startpos=start)


# --- audiobooks ------------------------------------------------------------------

def audiobooks(c, pid, _):
    v = View(c, pid)
    for sid, action in ((30041, "books_progress"), (30040, "books"), (30043, "authors"), (30044, "series"),
                        (30045, "collections"), (30046, "books_favourite"), (30042, "books_finished")):
        v.folder(L(sid), url(action=action, p=pid))
    v.done()


def book_list(c, pid, books, sort=True):
    progress = c.book_progress_all()
    v = View(c, pid, "albums")
    for b in books:
        v.book(b, progress.get(b["id"]))
    v.done(sort=(xbmcplugin.SORT_METHOD_ALBUM_IGNORE_THE, xbmcplugin.SORT_METHOD_ARTIST_IGNORE_THE)
           if sort else None)


def books(c, pid, _):
    book_list(c, pid, c.books())


def books_progress(c, pid, _):
    progress = c.book_progress_all()
    started = sorted((bid for bid, p in progress.items() if not p.get("completed")),
                     key=lambda bid: progress[bid].get("updated_at") or "", reverse=True)
    by_id = {b["id"]: b for b in c.books()}
    book_list(c, pid, [by_id[bid] for bid in started if bid in by_id], sort=False)


def books_finished(c, pid, _):
    progress = c.book_progress_all()
    book_list(c, pid, [b for b in c.books() if progress.get(b["id"], {}).get("completed")])


def books_favourite(c, pid, _):
    by_id = {b["id"]: b for b in c.books()}
    book_list(c, pid, [by_id[bid] for bid in c.favourite_book_ids() if bid in by_id])


def authors(c, pid, params):
    if params.get("id"):
        return book_list(c, pid, c.author_books(params["id"]))
    v = View(c, pid, "artists")
    for a in c.authors():
        v.folder(a.get("name") or "?", url(action="authors", p=pid, id=a["id"]), cover=a.get("image"))
    v.done(sort=SORT_LABEL)


def series(c, pid, params):
    if params.get("id"):
        entries = sorted(c.series_one(params["id"]).get("books", []), key=lambda e: e.get("position") or 0)
        by_id = {b["id"]: b for b in c.books()}
        return book_list(c, pid, [by_id[e["book_id"]] for e in entries if e["book_id"] in by_id], sort=False)
    v = View(c, pid)
    for s in c.series():
        v.folder(s.get("name") or "?", url(action="series", p=pid, id=s["id"]),
                 L(30064) % len(s.get("books", [])))
    v.done(sort=SORT_LABEL)


def collections(c, pid, params):
    if params.get("id"):
        return book_list(c, pid, c.collection_books(params["id"]))
    v = View(c, pid)
    for col in c.collections():
        v.folder(col.get("name") or "?", url(action="collections", p=pid, id=col["id"]),
                 L(30064) % col.get("book_count", 0), cover=col.get("image"))
    v.done(sort=SORT_LABEL)


def book(c, pid, params):
    bid = params["id"]
    b = c.book(bid) or {}
    files = b.get("files") or []
    progress = c.book_progress(bid)
    cover = b.get("cover")
    v = View(c, pid, "songs")
    if progress and not progress.get("completed") and progress.get("position_secs", 0) > 10:
        v.action("[B]%s[/B]" % (L(30052) % clock(progress["position_secs"])),
                 url(action="playbook", p=pid, id=bid, resume=1), cover=cover)
    v.action("[B]%s[/B]" % L(30053), url(action="playbook", p=pid, id=bid), cover=cover)
    chapters = b.get("chapters") or []
    if len(chapters) > 1:
        v.folder(L(30054), url(action="chapters", p=pid, id=bid), L(30065) % len(chapters), cover=cover)
    if len(files) > 1:
        for n, f in enumerate(files):
            v.action("%s" % (f.get("title") or L(30056) % (n + 1)),
                     url(action="playbook", p=pid, id=bid, file=f["id"]), cover=cover)
            v.items[-1][1].setLabel2(clock(f.get("duration_secs")))
    v.done()


def chapters(c, pid, params):
    bid = params["id"]
    b = c.book(bid) or {}
    files = b.get("files") or []
    v = View(c, pid, "songs")
    for ch in sorted(b.get("chapters") or [], key=lambda ch: ch.get("position") or 0):
        fid = ch.get("file_id") or (files[0]["id"] if files else None)
        v.action(ch.get("title") or "?", url(action="playbook", p=pid, id=bid, file=fid,
                                              at=int(ch.get("start_time_secs") or 0)), cover=b.get("cover"))
        v.items[-1][1].setLabel2(clock(ch.get("start_time_secs")))
    v.done()


def playbook(c, pid, params):
    """Plays a book as a playlist of its files, from the saved place, a chosen
    part or a chapter."""
    close_listing()
    bid = params["id"]
    b = c.book(bid) or {}
    files = b.get("files") or []
    if not files:
        return
    start, seek = 0, 0
    if params.get("file"):
        start = next((i for i, f in enumerate(files) if f["id"] == params["file"]), 0)
        seek = int(params.get("at") or 0)
    elif params.get("resume"):
        progress = c.book_progress(bid)
        if progress and not progress.get("completed"):
            start = next((i for i, f in enumerate(files) if f["id"] == progress.get("file_id")), 0)
            seek = int(progress.get("file_position_secs") or 0)
    v = View(c, pid)
    for n, f in enumerate(files):
        label = f.get("title") or b.get("title") or "?"
        li = v.playable(label, url(action="bookfile", p=pid, id=bid, file=f["id"], n=n + 1, of=len(files),
                                   seek=seek if n == start else None, last=1 if n == len(files) - 1 else 0),
                        cover=b.get("cover"),
                        info=dict(title=label, album=b.get("title"), artist=b.get("author"),
                                  duration=f.get("duration_secs"), track=n + 1, mediatype="song"))
        li.setLabel2(b.get("author") or "")
    play_items(v.items, start)


def bookfile(c, pid, params):
    bid, fid = params["id"], params["file"]
    stream = c.book_stream(fid)
    b = c.book(bid) or {}
    files = b.get("files") or []
    f = next((f for f in files if f["id"] == fid), {})
    # The chapters inside this file, from its start, for the Now playing screen.
    chapters = [{"title": ch.get("title") or "", "start": float(ch.get("start_time_secs") or 0)}
                for ch in sorted(b.get("chapters") or [], key=lambda ch: ch.get("position") or 0)
                if ch.get("file_id") in (fid, None if len(files) == 1 else fid)]
    n, of = int(params.get("n") or 1), int(params.get("of") or 1)
    context = L(30022) if of == 1 else "%s · %s" % (L(30022), L(30076) % (n, of))
    shared.remember(stream, {"pid": pid, "kind": "audiobook", "id": bid, "part": fid,
                             "duration": f.get("duration_secs"), "seek": int(params.get("seek") or 0),
                             "last_part": params.get("last") == "1", "chapters": chapters,
                             "cover": View(c, pid).art(b.get("cover")) or "",
                             "context": context}, src=SELF)
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=stream, offscreen=True))


# --- podcasts --------------------------------------------------------------------

def podcasts(c, pid, _):
    unplayed = c.unplayed_counts()
    v = View(c, pid, "albums")
    for f in c.feeds():
        n = unplayed.get(f["id"], 0)
        # An uploaded show has no feed to check.
        context = [] if f.get("source") == "upload" else [
            (L(30060), "RunPlugin(%s)" % url(action="refreshfeed", p=pid, id=f["id"]))]
        v.folder(f.get("title") or "?", url(action="feed", p=pid, id=f["id"]),
                 L(30061) % n if n else (f.get("author") or ""),
                 cover=f.get("cover"), context=context,
                 info=dict(album=f.get("title"), artist=f.get("author"), comment=f.get("description"),
                           mediatype="album"))
    v.done(sort=SORT_LABEL)


def feed(c, pid, params):
    fid = params["id"]
    f = c.feed(fid) or {}
    eps, more = c.episodes(fid, limit=100, cursor=params.get("cursor"))
    v = View(c, pid, "songs")
    for e in eps:
        v.episode(e, f.get("title"), f.get("cover"))
    if more:
        v.folder("[B]%s[/B]" % L(30057), url(action="feed", p=pid, id=fid, cursor=more))
    v.done()


def episode(c, pid, params):
    eid = params["id"]
    progress = c.episode_progress(eid) or {}
    seek = 0
    pos = progress.get("position_secs") or 0
    if pos > 30 and not progress.get("completed"):
        if params.get("resume"):
            seek = pos
        else:
            choice = xbmcgui.Dialog().contextmenu([L(30052) % clock(pos), L(30053)])
            if choice < 0:
                xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem(offscreen=True))
                return
            seek = pos if choice == 0 else 0
    stream = c.episode_stream(eid)
    shared.remember(stream, {"pid": pid, "kind": "podcast", "id": eid,
                             "duration": int(params.get("dur") or 0), "seek": int(seek),
                             "cover": View(c, pid).art(params.get("cover")) or "",
                             "context": "%s · %s" % (L(30023), params.get("ft") or "")}, src=SELF)
    xbmcplugin.setResolvedUrl(HANDLE, True, xbmcgui.ListItem(path=stream, offscreen=True))


def mark(c, pid, params):
    c.mark_episode(params["id"], params.get("done") == "1")
    xbmc.executebuiltin("Container.Refresh")


def refreshfeed(c, pid, params):
    c.refresh_feed(params["id"])
    notify(L(30073))
    xbmc.executebuiltin("Container.Refresh")


# --- search ----------------------------------------------------------------------

def search(c, pid, params):
    q = params.get("q")
    if not q:
        # Ask once, then open a results page that carries the query, so going
        # back to it doesn't ask again.
        q = xbmcgui.Dialog().input(L(30024))
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        if q:
            xbmc.executebuiltin("Container.Update(%s)" % url(action="search", p=pid, q=q))
        return
    v = View(c, pid, "songs")
    found = c.search(q)
    # Someone looking for a band on a TV types its name: the artist and their
    # albums come first, the songs that matched last.
    for a in found["artists"]:
        v.folder(a.get("artist") or "?", url(action="artist", p=pid, id=a["id"]), cover=a.get("cover"),
                 info=dict(artist=a.get("artist"), mediatype="artist"))
    for a in found["albums"]:
        v.album(a)
    for b in found["books"]:
        v.book(b)
    for f in found["podcasts"]:
        v.folder("%s: %s" % (L(30068), f.get("title") or "?"), url(action="feed", p=pid, id=f["id"]),
                 f.get("author") or "", cover=f.get("cover"))
    for e in found["episodes"]:
        v.episode(e, e.get("feed_title"), e.get("feed_cover"))
    for t in found["tracks"]:
        v.track(t)
    v.done()


ROUTES = {
    "home": home, "continue": continue_listening,
    "music": music, "artists": artists, "artist": artist, "albums": albums, "album": album,
    "songs": songs, "genres": genres, "genre": genre, "playlists": playlists, "playlist": playlist,
    "smart": smart, "favourites": favourites, "recent": recent, "random": random_mix,
    "track": track, "playall": playall,
    "audiobooks": audiobooks, "books": books, "books_progress": books_progress,
    "books_finished": books_finished, "books_favourite": books_favourite, "authors": authors,
    "series": series, "collections": collections, "book": book, "chapters": chapters,
    "playbook": playbook, "bookfile": bookfile,
    "podcasts": podcasts, "feed": feed, "episode": episode, "mark": mark, "refreshfeed": refreshfeed,
    "search": search,
}
PLAY_ACTIONS = ("track", "bookfile", "episode")


def run():
    params = dict(parse_qsl(sys.argv[2][1:] if len(sys.argv) > 2 else ""))
    action = params.get("action") or "root"
    if action == "root":
        return root(params)
    if action == "add":
        return add(params)
    if action == "remove":
        return remove(params)
    if action == "nowplaying":
        from . import nowplaying
        close_listing()
        return nowplaying.show()
    handler = ROUTES.get(action)
    if not handler:
        return xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    pid = params.get("p", "")
    try:
        handler(api.Client(pid), pid, params)
    except Exception as e:  # noqa: BLE001 — shown to the user
        xbmc.log("own.audio: %s failed: %r" % (action, e), xbmc.LOGERROR)
        if isinstance(e, api.SignedOut):
            p = profiles.get(pid)
            notify(L(30014) % (p["name"] if p else "?"), error=True)
        else:
            notify(error_text(e), error=True)
        if action in PLAY_ACTIONS:
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem(offscreen=True))
        elif HANDLE >= 0:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
