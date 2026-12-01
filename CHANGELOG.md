# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/).

## [1.0.0] — 2026-11-28

### Changed

- On own.audio's API v2: sign-in, browsing, search, playback links, covers, saved places and
  listening history. Albums, genres, recently added and the random mix are read from the
  server instead of from every track at once.
- Signs in to `https://api.own.audio` by default.
- Covers are signed links Kodi loads directly; the background service no longer serves them
  on `127.0.0.1`.
- An episode the server hasn't stored plays from the publisher's file, instead of being
  fetched by the server first.
- Signing someone out revokes their session on the server.
- Uploaded podcasts no longer offer "Check for new episodes": they have no feed.

### Removed

- The number of albums beside each artist, of books beside each author and of songs beside
  each genre: API v2's lists don't carry them.

### Fixed

- The progress bar on the Now playing screen showed the skin's own bar, in its colours and at
  the wrong length; it now follows the time.
- A song Kodi got ready ahead of time (the next one in an album or playlist) wasn't followed:
  no listening history, and the Now playing screen didn't know it.
- Listening history: a song that played to the end in a queue was reported as skipped, and one
  skipped with "next" as stopped.

### Added

- Search also finds artists and albums, listed before the songs.

## [0.1.3] — 2026-10-31

### Fixed

- The Now playing screen and Kodi's own full-screen music view kept swapping. The service
  closed Kodi's view with "Back", which reached whichever window was on top — often the
  freshly opened Now playing screen. "Back" now goes to Kodi's view only, and Now playing
  opens once that has closed.
- Opening Now playing logged an error: Kodi focuses a button before the screen has finished
  setting up.

## [0.1.2] — 2026-10-31

### Added

- An own.audio Now playing screen: large cover over a dimmed backdrop, title, artist, album,
  the chapter you're in, progress, previous / back 15 s / play-pause / forward 30 s / next,
  chapters, playback speed (where Kodi can change tempo), a sleep timer (15–90 minutes or at
  the end of the current item) and what's up next. In audiobooks, previous and next move
  between chapters. It opens when own.audio playback starts (a setting) and from "Now playing"
  in each person's menu.
- Covers are the backdrop behind a focused item; books and episodes show their description.

## [0.1.1] — 2026-10-31

### Fixed

- "Add someone…" didn't open the sign-in screen: Kodi gave up on it as a folder that never
  listed anything. It is an action now.

## [0.1.0] — 2026-10-31

### Added

- First version, on own.audio's own API. Sign-in with a code and QR approved on a phone;
  several people per Kodi.
- Continue listening; Music (artists, albums, songs, genres, playlists, smart playlists,
  favourites, recently added, random mix); Audiobooks (in progress, all, authors, series,
  collections, favourites, finished, chapters and parts); Podcasts (unplayed counts, resume,
  mark as played, check for new episodes, fetch-and-play); Search.
- A background service saves audiobook and episode positions, reports listening sessions and
  serves covers on `127.0.0.1`.
- Defaults to the canary server until the first release.
