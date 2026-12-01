# own.audio for Kodi

A Kodi add-on (`plugin.audio.ownaudio`) for your [own.audio](https://www.own.audio) library:
music, audiobooks and podcasts. Kodi 19 (Matrix) or later.

- Sign in by scanning a code with your phone, no typing on the TV. Several people can sign in
  on one Kodi, and each gets their own library.
- **Continue listening**: books and episodes you started on any device.
- **Music**: artists, albums, songs, genres, playlists, smart playlists, favourites, recently
  added and a random mix.
- **Audiobooks**: in progress, all books, authors, series, collections, favourites and finished.
  A book resumes where you stopped and lists its chapters.
- **Podcasts**: your shows with unplayed counts. Episodes resume and can be marked as played.
- **Search** across all three.
- A **Now playing** screen with chapters, skip back 15 s / forward 30 s and a sleep timer.
  Playback speed shows up only where Kodi can change the tempo; Kodi's music player can't,
  so on most systems there is none.

Where you are in a book or episode is saved to own.audio, so you can carry on in the other apps.

## Install

1. Download `plugin.audio.ownaudio-<version>.zip` from the
   [releases page](https://github.com/own-audio/kodi/releases).
2. In Kodi, go to Settings → System → Add-ons and turn on **Unknown sources**.
3. Settings → Add-ons → **Install from zip file**, and pick the zip. Kodi installs the two
   add-ons it needs from its own repository.
4. Open own.audio under Add-ons → Music add-ons and choose **Add someone…**.

The add-on signs in to `https://api.own.audio`. If you run your own own.audio server, set its
address in the add-on's settings before signing in.

## Build

```bash
./build.sh      # dist/plugin.audio.ownaudio-<version>.zip
```

Kodi won't reinstall a zip with the same version, so bump it in `addon.xml` for each build you
install.

## Privacy

The add-on talks only to the own.audio server you set. Sign-in tokens are kept in Kodi's add-on
data folder, readable only by the user running Kodi.

## License

[MPL-2.0](LICENSE). Changes are in [CHANGELOG.md](CHANGELOG.md).
