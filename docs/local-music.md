---
type: Concept
title: Local music
description: Songs from folders on the phone in the library - the Music Folders setting, the scanner and its index, how albums are grouped, how a file is matched with a song the phone already has, how the phone's pages and the player use them, and what of issue 116 is still to do.
tags: [local-music, library, scanner, gstreamer, flatpak, offline]
resource: ../nauta/local_music.py
generated: { by: claude-code/2.1.332, at: 2026-12-17T18:00:00Z }
sources:
  - id: nauta-116
    resource: https://github.com/nexumia-de/nauta/issues/116
    title: Nauta, local music from folders on the phone in the library (decided by the owner on 2026-12-17)
  - id: toolkit-folders
    resource: ../../phosh-toolkit/docs/folders.md
    title: phosh-toolkit, Folders the user chooses
---

# What is done (first part of #116)

Songs the user has as files appear in Nauta's library next to the
server's music[^nauta-116]. This part makes the folders, the scan and the
phone's pages; the merge into the server's pages, likes, playlists and plays
of local songs, and the use without a server follow (see [still
to do](#still-to-do)).

- **Music Folders** (Preferences → General, `preferences.py`, the toolkit's
  `FolderGroup`, [folders](../../phosh-toolkit/docs/folders.md)):
  `~/Music` (can be switched off) and the folders the user adds, several
  allowed, removal with Undo. Saved in the account (`music_folders`,
  `music_default_on`). The issue named "Preferences → Library"; Preferences
  has no Library page, and a fifth page would not fit the bottom bar at
  360 px, so the group is on General.
- **Flatpak**: `--filesystem=xdg-music:ro` for `~/Music` (manifest);
  other folders come through the file chooser portal and need no further
  permission, their paths are kept as the portal gave them. (The toolkit's
  Flathub document is shared and not changed here.)
- **Scanner** (`local_scan.py`, `local_tags.py`, a worker thread started by
  `LocalMusic.rescan()`): audio files `flac`, `mp3`, `m4a`, `ogg`, `opus`,
  `wav`; hidden files and folders and symbolic links are left out; tags
  from GStreamer's `decodebin` (the file is prerolled and its tag messages
  collected; the host and the Flatpak runtime both have it; the
  `GstPbutils` Discoverer is not used because its typelib is missing on the
  development host, and the issue's "measure, then `mutagen`" stays open):
  title, artist, album, album artist, track, disc, year, genre, duration,
  MusicBrainz recording and album id, and an embedded picture. A file that is
  not readable audio is kept in the index with no tags and is not read again
  until it changes.
- **Index**: `$XDG_CACHE_HOME/nauta/local/local.json`, `{path: {size, mtime,
  tags, cover}}`: only new and changed files are read again, removed files
  go. The picture of an album is `cover.jpg`, `folder.jpg`, `cover.png`,
  `folder.png`, `front.jpg`, `front.png` of the file's folder, else the
  embedded picture saved once per album next to the index. Scans start
  after sign-in (each start) and when the folder list changes; a request
  while one runs makes another follow. Not yet: pull to refresh.
- **Songs, albums, artists** (`local_library.py`): ids of their own
  (`local:`, `local-al:`, `local-ar:`, `local-cv:` plus a hash of the path or
  the album key), so a page can tell them from the server's
  (`is_local()`). Albums are grouped by MusicBrainz album id, else album
  artist and album (case-insensitive). A song without a title is named after
  its file; without an artist "Unknown".
- **Match** (`local_library.Matcher`): the same MusicBrainz recording id, else
  the same normalised (letters and digits only, no accents, case folded)
  artist, album, title and track number with a duration within 2 seconds
  (a file whose length is unknown, an mp3 without a header, matches on its
  tags). Used now to show a local song that is also a download once: the
  download is shown and plays. The server's songs are not matched yet.
- **The phone's pages** (`stored.Stored`): the albums, artists, search and
  covers of the phone include local songs, so they show with the **On This
  Phone** toggle (the Downloaded toggle, renamed: tooltip "On This Phone",
  offline "On this phone only while offline") and while offline. A scan
  that found other songs reloads the views that show the phone
  (`MainPage.phone_changed`). The row mark says "Downloaded" for them too.
- **Playing**: `Offline.uri()` gives the file's `file://` URI for a local
  song, `Offline.downloaded()` and `playable()` are true while the file is
  there, so it plays in Offline Mode and without any server. The player does
  not scrobble local songs and the smart downloads' history does not take
  them (the server does not know them; the issue's hand-over when a song is
  matched is still to do).
- **Not counted as local**: the songs Nauta downloaded into a folder
  ([download folder](offline.md#download-folder-117)): the window gives the
  scan the paths of the offline index (`Window._own_files`), so a download
  folder inside a Music Folder does not show its songs twice.

- **What a file only on the phone can't do yet** (until the hand-over):
  its song menu has no Like, Add to Playlist, Song Radio, Go to Album or
  Go to Artist (a menu item has no tooltip to say why, so they are left
  out); a collection menu has no Add to Playlist, Album Radio or Go to
  Artist; the heart of a local album, artist and of Now Playing is
  insensitive with the tooltip "Only on this phone, can't be liked yet",
  Artist Radio too ("Only on this phone, no radio yet"); the album's Download
  button is hidden (it is on the phone). Album, artist and lyrics pages of
  local ids are read from the phone also online (`Reader.read`), and the
  artist page asks no server for popular songs and similar artists.
  Nothing is scrobbled.

# Still to do

What of #116 is not here, in the order the issue lists it:

- Merge into the server's pages online (albums, artists, search, Liked
  Songs with the server's music): a local song that is on the server is shown
  once and plays from the file; local-only songs are added. Needs the match
  against the server's songs (the `Matcher` is ready).
- Local likes, local playlist entries (with their position after a server
  entry) and local plays with hand-over to the server when a song is
  matched; the marks "only on this phone" and "3 songs only on this
  phone". 
- Use without a server account (a second choice beside Connect on the first
  start).
- A demo library with a local folder for screenshots and the release
  screenshots.
- On the phone: scan time and memory for the owner's `~/Music`, a folder on
  the microSD card ([owner checks](owner-checks.md#local-music-116)).

# Tests

`tests/test_local_music.py`: tags of a flac file, an untagged and a broken
file, the scan (hidden, broken and non-audio files, only changed files read
again, skipped downloads, stop, embedded picture, the index on disk),
grouping, the match, `LocalMusic` in its thread (folder change, a folder
that is gone), the phone's library with local songs and a duplicate;
`tests/test_local_ui.py`: Music Folders in Preferences, the phone's pages
and playing a local file. The audio files are made by GStreamer at test time
(`tests/local_files.py`). `conftest.py` makes the default Music folder
empty so no test scans the real `~/Music`.

[^nauta-116]: https://github.com/nexumia-de/nauta/issues/116
