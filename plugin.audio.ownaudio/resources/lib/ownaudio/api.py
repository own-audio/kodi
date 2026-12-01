"""own.audio's API v2, the same one the own.audio apps use.

Signing in is the TV-style device flow (RFC 8628): Kodi shows a code, someone
approves it on their phone, and Kodi gets an access token and a refresh token.
Both are kept per person; the access token is renewed when the server says it
expired.

The screens work with plain dicts in seconds; the records v2 sends (ids and
credits, milliseconds, `included` lists) are turned into those here.
"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import profiles

TIMEOUT = 20
UA = "own.audio-kodi"
DEVICE_KIND = "other"
PAGE = 500
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class ApiError(Exception):
    pass


class SignedOut(ApiError):
    """The session is gone (revoked, or the account was removed)."""


def _url(server, path):
    return server.rstrip("/") + path


def _secs(ms):
    return int((ms or 0) // 1000)


def _error(r):
    try:
        return r.json().get("error") or ""
    except ValueError:
        return ""


# --- device sign-in ------------------------------------------------------------

def device_start(server, device_name):
    r = requests.post(_url(server, "/api/v2/auth/device"),
                      json={"device_name": device_name, "device_kind": DEVICE_KIND},
                      headers={"User-Agent": UA}, timeout=TIMEOUT)
    if r.status_code == 429:
        raise ApiError("Too many attempts. Try again in a minute.")
    r.raise_for_status()
    return r.json()


def device_poll(server, device_code):
    """(status, tokens): approved / authorization_pending / slow_down / denied / expired."""
    r = requests.post(_url(server, "/api/v2/auth/token"),
                      json={"grant_type": DEVICE_GRANT, "device_code": device_code},
                      headers={"User-Agent": UA}, timeout=TIMEOUT)
    if r.status_code == 200:
        return "approved", r.json()
    if r.status_code == 429:
        return "slow_down", None
    error = _error(r)
    if error in ("authorization_pending", "slow_down"):
        return error, None
    if error == "access_denied":
        return "denied", None
    if error in ("expired_token", "invalid_grant"):
        return "expired", None
    raise ApiError("Sign-in failed (HTTP %d)" % r.status_code)


def profile_from_login(server, tokens):
    server = server.rstrip("/")
    r = requests.get(_url(server, "/api/v2/me"), timeout=TIMEOUT,
                     headers={"User-Agent": UA, "Authorization": "Bearer " + tokens["access_token"]})
    r.raise_for_status()
    me = r.json()
    return {
        "server": server,
        "user_id": me.get("id", ""),
        "name": me.get("display_name") or me.get("email", ""),
        "email": me.get("email", ""),
        "token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
    }


# --- turning v2 records into what the screens show -------------------------------

class Included(object):
    """The records a page embedded (`include=`), by id."""

    def __init__(self, *pages):
        self.contributors, self.albums, self.genres, self.podcasts = {}, {}, {}, {}
        self.books, self.episodes = {}, {}
        for page in pages:
            self.add((page or {}).get("included"))

    def add(self, inc):
        for key in ("contributors", "albums", "genres", "podcasts", "books", "episodes"):
            for rec in (inc or {}).get(key) or []:
                getattr(self, key)[rec["id"]] = rec
        return self


def credit_line(rec, inc, roles):
    """The names credited in these roles, joined the way the credit reads."""
    parts = []
    for c in sorted((c for c in rec.get("credits") or [] if c.get("role") in roles),
                    key=lambda c: c.get("position") or 0):
        name = c.get("credited_as") or inc.contributors.get(c["contributor_id"], {}).get("name")
        if name:
            parts.append((name, c.get("join_phrase") or ""))
    out = ""
    for i, (name, join) in enumerate(parts):
        out += name
        if i < len(parts) - 1:
            out += join or ", "
    return out


def track_view(t, inc):
    album = inc.albums.get(t.get("album_id")) or {}
    genre = next((inc.genres[g]["name"] for g in t.get("genre_ids") or [] if g in inc.genres), None)
    return {
        "id": t["id"], "title": t.get("title"), "artist": credit_line(t, inc, ("artist", "featured")),
        "album": album.get("title"), "album_id": t.get("album_id"),
        "album_artist": credit_line(album, inc, ("artist",)) if album else None,
        "genre": genre, "duration_secs": _secs(t.get("duration_ms")) or None,
        "track_number": t.get("track_number"), "disc_number": t.get("disc_number"),
        "cover": t.get("image") or album.get("image"),
    }


def album_view(a, inc):
    return {"id": a["id"], "album": a.get("title"), "artist": credit_line(a, inc, ("artist",)),
            "cover": a.get("image")}


def book_view(b, inc):
    return {
        "id": b["id"], "title": b.get("title"), "author": credit_line(b, inc, ("author",)),
        "published_year": b.get("published_year"), "description": b.get("description"),
        "total_duration_secs": _secs(b.get("duration_ms")), "cover": b.get("image"),
    }


def podcast_view(p, inc):
    return {"id": p["id"], "title": p.get("title"), "author": credit_line(p, inc, ("host",)),
            "description": p.get("description"), "cover": p.get("image"), "source": p.get("source")}


def episode_view(e, progress=None):
    progress = progress or {}
    return {
        "id": e["id"], "feed_id": e["podcast_id"], "title": e.get("title"),
        "description": e.get("description"), "published_at": e.get("published_at"),
        "duration_secs": _secs(e.get("duration_ms")) or None, "cover": e.get("image"),
        "stored": e.get("stored", True),
        "completed": bool(progress.get("finished")), "progress_secs": _secs(progress.get("position_ms")),
    }


def progress_view(p):
    return {"position_secs": _secs(p.get("position_ms")), "completed": bool(p.get("finished")),
            "file_id": p.get("file_id"), "file_position_secs": _secs(p.get("file_position_ms")),
            "updated_at": p.get("updated_at")}


# --- signed-in client ------------------------------------------------------------

class Client(object):
    def __init__(self, pid):
        self.pid = pid
        self.http = requests.Session()
        self.http.headers["User-Agent"] = UA
        p = profiles.get(pid)
        if not p:
            raise SignedOut("Unknown profile")
        self.server = p["server"]

    def _send(self, method, path, **kw):
        p = profiles.get(self.pid)
        if not p:
            raise SignedOut("Unknown profile")
        headers = dict(kw.pop("headers", None) or {}, Authorization="Bearer " + p["token"])
        return p["token"], self.http.request(method, _url(p["server"], path), headers=headers,
                                             timeout=kw.pop("timeout", TIMEOUT), **kw)

    def _refresh(self, stale_token):
        with profiles.lock():
            p = profiles.get(self.pid)
            if not p:
                raise SignedOut("Unknown profile")
            if p["token"] != stale_token:
                return  # another process renewed it while we waited
            r = requests.post(_url(p["server"], "/api/v2/auth/token"),
                              json={"grant_type": "refresh_token", "refresh_token": p["refresh_token"]},
                              headers={"User-Agent": UA}, timeout=TIMEOUT)
            if r.status_code in (400, 401, 403):
                raise SignedOut("Signed out")
            r.raise_for_status()
            d = r.json()
            profiles.update(self.pid, token=d["access_token"], refresh_token=d["refresh_token"])

    def request(self, method, path, **kw):
        token, r = self._send(method, path, **dict(kw))
        if r.status_code == 401:
            self._refresh(token)
            token, r = self._send(method, path, **kw)
            if r.status_code == 401:
                raise SignedOut("Signed out")
        return r

    def call(self, method, path, params=None, body=None):
        if params:
            params = {k: v for k, v in params.items() if v is not None}
        r = self.request(method, path, params=params or None, json=body)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json() if r.content else None

    def get(self, path, **params):
        return self.call("GET", path, params=params or None)

    def pages(self, path, **params):
        """Every page of a cursor-paged list: (items, the pages' included records)."""
        items, inc, cursor = [], Included(), None
        while True:
            page = self.get(path, limit=PAGE, cursor=cursor, **params) or {}
            items.extend(page.get("items") or [])
            inc.add(page.get("included"))
            cursor = page.get("next")
            if not cursor:
                return items, inc

    def revoke(self):
        """Signs this Kodi out on the server."""
        p = profiles.get(self.pid)
        if p:
            self.request("POST", "/api/v2/auth/revoke", json={"token": p["refresh_token"]})

    # --- cached lists ----------------------------------------------------------
    def cached(self, key, ttl, fetch):
        """Kodi starts a fresh add-on process for every screen, so the big lists
        (every track, every book) are kept on disk for a few minutes."""
        path = os.path.join(profiles.data_dir(), "cache-%s-%s.json" % (self.pid, key))
        try:
            if time.time() - os.path.getmtime(path) < ttl:
                with open(path) as f:
                    return json.load(f)
        except (OSError, ValueError):
            pass
        data = fetch()
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
        return data

    def drop_cache(self):
        for name in os.listdir(profiles.data_dir()):
            if name.startswith("cache-%s-" % self.pid):
                try:
                    os.remove(os.path.join(profiles.data_dir(), name))
                except OSError:
                    pass

    # --- home ------------------------------------------------------------------
    def continue_listening(self):
        """Books and episodes started and not finished, most recent first."""
        page = self.get("/api/v2/me/progress", kind="book,episode", unfinished="true", limit=50,
                        include="items,podcasts,contributors") or {}
        inc = Included(page)
        out = []
        for p in page.get("items") or []:
            pos = _secs(p.get("position_ms"))
            if p["kind"] == "book" and p["id"] in inc.books:
                b = book_view(inc.books[p["id"]], inc)
                out.append(dict(kind="Book", position_secs=pos, **b))
            elif p["kind"] == "episode" and p["id"] in inc.episodes:
                e = inc.episodes[p["id"]]
                show = inc.podcasts.get(e["podcast_id"]) or {}
                out.append(dict(episode_view(e, p), kind="Episode", position_secs=pos,
                                feed_title=show.get("title"), cover=e.get("image") or show.get("image")))
        return out

    def search(self, q):
        d = self.get("/api/v2/search", q=q, limit=50, types="artists,albums,tracks,books,podcasts,episodes",
                     include="albums,contributors") or {}
        inc = Included(d)
        shows = {}
        for e in d.get("episodes") or []:
            if e["podcast_id"] not in shows:
                shows[e["podcast_id"]] = self.get("/api/v2/podcasts/%s" % e["podcast_id"]) or {}
        return {
            "artists": [{"id": a["id"], "artist": a.get("name"), "cover": a.get("image")}
                        for a in d.get("artists") or []],
            "albums": [album_view(a, inc) for a in d.get("albums") or []],
            "tracks": [track_view(t, inc) for t in d.get("tracks") or []],
            "books": [book_view(b, inc) for b in d.get("books") or []],
            "podcasts": [podcast_view(p, inc) for p in d.get("podcasts") or []],
            "episodes": [dict(episode_view(e), feed_title=shows[e["podcast_id"]].get("title"),
                              feed_cover=shows[e["podcast_id"]].get("image"))
                         for e in d.get("episodes") or []],
        }

    # --- music -----------------------------------------------------------------
    def _tracks(self, path="/api/v2/tracks", **params):
        items, inc = self.pages(path, include="albums,contributors,genres", **params)
        return [track_view(t, inc) for t in items]

    def tracks(self):
        return self.cached("tracks", 300, lambda: self._tracks(sort="title"))

    def album_tracks(self, album_id):
        return self._tracks(album_id=album_id, sort="album")

    def genre_tracks(self, genre_id):
        return self._tracks(genre_id=genre_id, sort="title")

    def recent_tracks(self, n=200):
        page = self.get("/api/v2/tracks", sort="added", limit=n, include="albums,contributors,genres") or {}
        inc = Included(page)
        return [track_view(t, inc) for t in page.get("items") or []]

    def random_tracks(self, n=100):
        page = self.get("/api/v2/tracks/random", limit=n, include="albums,contributors,genres") or {}
        inc = Included(page)
        return [track_view(t, inc) for t in page.get("items") or []]

    def favourite_tracks(self):
        """There is no list of favourite tracks with their records; each is read
        on its own, a few at a time."""
        ids = [f["id"] for f in self.pages("/api/v2/me/favourites", kind="track")[0]]

        def one(tid):
            t = self.get("/api/v2/tracks/%s" % tid, include="albums,contributors,genres")
            return track_view(t, Included(t)) if t else None

        with ThreadPoolExecutor(max_workers=6) as pool:
            return [t for t in pool.map(one, ids) if t]

    def albums(self, artist_id=None):
        items, inc = self.pages("/api/v2/albums", include="contributors", contributor_id=artist_id)
        return [album_view(a, inc) for a in items]

    def artists(self):
        return [{"id": a["id"], "artist": a.get("name"), "cover": a.get("image")}
                for a in self.pages("/api/v2/artists")[0]]

    def genres(self):
        return self.pages("/api/v2/genres")[0]

    def playlists(self):
        return [{"id": p["id"], "name": p.get("name"), "track_count": p.get("track_count", 0),
                 "cover": p.get("image")} for p in self.pages("/api/v2/playlists")[0]]

    def playlist_tracks(self, pid):
        items, inc = self.pages("/api/v2/playlists/%s/entries" % pid, include="albums,contributors,genres")
        return [track_view(e["track"], inc) for e in sorted(items, key=lambda e: e.get("position") or 0)]

    def smart_playlists(self):
        return (self.get("/api/v2/smart-playlists") or {}).get("items") or []

    def smart_playlist_tracks(self, sid):
        d = self.call("POST", "/api/v2/smart-playlists/%s/resolve" % sid,
                      params={"include": "albums,contributors,genres"}) or {}
        inc = Included(d)
        return [track_view(t, inc) for t in d.get("items") or []]

    def stream(self, kind, item_id):
        """A signed link Kodi can play without the session. Kodi plays almost
        every format, so the server sends the original file."""
        info = self.call("POST", "/api/v2/playback-info",
                         body={"kind": kind, "id": item_id, "capabilities": {"direct": []}})
        if not info or not info.get("url"):
            raise ApiError("Nothing to play")
        return info["url"]

    def track_stream(self, tid):
        return self.stream("track", tid)

    # --- audiobooks ------------------------------------------------------------
    def _books(self, **params):
        items, inc = self.pages("/api/v2/books", include="contributors", **params)
        return [book_view(b, inc) for b in items]

    def books(self):
        return self.cached("books", 300, lambda: self._books(sort="title"))

    def book(self, bid):
        """The book with its files and chapters, both in seconds."""
        b = self.get("/api/v2/books/%s" % bid)
        if not b:
            return None
        out = book_view(b, Included(b))
        out["files"] = [{"id": f["id"], "title": f.get("title"), "position": f.get("position") or 0,
                         "duration_secs": _secs(f.get("duration_ms")) or None}
                        for f in sorted(b.get("files") or [], key=lambda f: f.get("position") or 0)]
        out["chapters"] = [{"title": ch.get("title"), "file_id": ch.get("file_id"),
                            "position": ch.get("position") or 0, "start_time_secs": (ch.get("start_ms") or 0) / 1000.0}
                           for ch in b.get("chapters") or []]
        return out

    def book_progress_all(self):
        return {p["id"]: progress_view(p) for p in self.pages("/api/v2/me/progress", kind="book")[0]}

    def book_progress(self, bid):
        p = self.get("/api/v2/me/progress/book/%s" % bid)
        return progress_view(p) if p else None

    def book_stream(self, fid):
        return self.stream("book_file", fid)

    def save_book_progress(self, bid, fid, position, completed):
        """`position` is where in the file `fid`, in seconds."""
        self.call("PUT", "/api/v2/me/progress/book/%s" % bid,
                  body={"file_id": fid, "file_position_ms": int(position * 1000), "finished": completed})

    def authors(self):
        return self.pages("/api/v2/authors")[0]

    def author_books(self, aid):
        return self._books(contributor_id=aid)

    def series(self):
        return self.pages("/api/v2/series")[0]

    def series_one(self, sid):
        return self.get("/api/v2/series/%s" % sid) or {}

    def collections(self):
        return self.pages("/api/v2/collections")[0]

    def collection_books(self, cid):
        items, inc = self.pages("/api/v2/collections/%s/books" % cid)
        return [book_view(e["book"], inc) for e in sorted(items, key=lambda e: e.get("position") or 0)]

    def favourite_book_ids(self):
        return [f["id"] for f in self.pages("/api/v2/me/favourites", kind="book")[0]]

    # --- podcasts --------------------------------------------------------------
    def feeds(self):
        items, inc = self.pages("/api/v2/podcasts", include="contributors")
        return [podcast_view(p, inc) for p in items]

    def feed(self, fid):
        p = self.get("/api/v2/podcasts/%s" % fid)
        return podcast_view(p, Included()) if p else None

    def unplayed_counts(self):
        return {u["podcast_id"]: u["unplayed"] for u in self.pages("/api/v2/me/podcasts/unplayed")[0]}

    def episodes(self, fid, limit=100, cursor=None):
        """One page of a show's episodes, with this listener's place in each,
        and the cursor of the next page."""
        page = self.get("/api/v2/podcasts/%s/episodes" % fid, limit=limit, cursor=cursor) or {}
        items = page.get("items") or []
        progress = {}
        if items:
            progress = {p["id"]: p for p in self.pages("/api/v2/me/progress", kind="episode")[0]}
        return [episode_view(e, progress.get(e["id"])) for e in items], page.get("next")

    def episode_stream(self, eid):
        """The server's copy, or the publisher's file when it has none."""
        return self.stream("episode", eid)

    def episode_progress(self, eid):
        p = self.get("/api/v2/me/progress/episode/%s" % eid)
        return progress_view(p) if p else None

    def save_episode_progress(self, eid, position, completed):
        self.call("PUT", "/api/v2/me/progress/episode/%s" % eid,
                  body={"position_ms": int(position * 1000), "finished": completed})

    def mark_episode(self, eid, completed):
        if completed:
            self.save_episode_progress(eid, 0, True)
        else:
            self.call("DELETE", "/api/v2/me/progress/episode/%s" % eid)

    def refresh_feed(self, fid):
        self.call("POST", "/api/v2/podcasts/%s/refresh" % fid)

    # --- listening history -----------------------------------------------------
    def report_play(self, play):
        self.call("POST", "/api/v2/me/plays", body={"plays": [play]})
