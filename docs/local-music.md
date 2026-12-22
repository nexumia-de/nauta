---
type: Concept
title: Local music
description: Songs from folders on the phone in the library - the Music Folders setting, the scanner and its index, how albums are grouped, how a file is matched with a song the phone or the server has, how the phone's and the server's pages and the player use them, likes, playlist entries and plays of songs only on the phone and their hand-over to the server, the demo folder, and what of issue 116 is still to do.
tags: [local-music, library, scanner, gstreamer, flatpak, offline]
resource: ../nauta/local_music.py
generated: { by: claude-code/2.1.332, at: 2026-12-17T21:00:00Z }
sources:
  - id: nauta-116
    resource: https://github.com/nexumia-de/nauta/issues/116
    title: Nauta, local music from folders on the phone in the library (decided by the owner on 2026-12-17)
  - id: nauta-131
    resource: https://github.com/nexumia-de/nauta/issues/131
    title: Nauta, likes, playlist entries and plays for songs only on the phone (the owner's decision of 2026-12-17 in #116)
  - id: toolkit-folders
    resource: ../../phosh-toolkit/docs/folders.md
    title: phosh-toolkit, Folders the user chooses
  - id: nd-lists
    resource: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/album_lists.go
    title: Navidrome server/subsonic/album_lists.go at c18b046 (getAlbumList2 size at most 500) and helpers.go (AlbumID3 musicBrainzId is the MusicBrainz album id)
---

# What is done

Songs the user has as files appear in Nauta's library next to the
server's music[^nauta-116]. The first part made the folders, the scan and
the phone's pages; the second the merge into the server's pages and the
demo folder. Likes, playlists and plays of local songs and the use without a
server follow (see [still to do](#still-to-do)).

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
  tags). Used to show a local song that is also a download once (the
  download is shown and plays) and to find the server's songs that are a
  file ([in the server's pages](#in-the-servers-pages)).
- **The phone's pages** (`stored.Stored`): the albums, artists, search and
  covers of the phone include local songs, so they show with the **On This
  Phone** toggle (the Downloaded toggle, renamed: tooltip "On This Phone",
  offline "On this phone only while offline") and while offline. A scan
  that found other songs reloads the views that show the phone
  (`MainPage.phone_changed`). The row mark says "Downloaded" for them too.
- **Playing**: `Offline.uri()` gives the file's `file://` URI for a local
  song, `Offline.downloaded()` and `playable()` are true while the file is
  there, so it plays in Offline Mode and without any server. A play of a
  song only on the phone is kept on the phone and scrobbled after the
  [hand-over](#hand-over).
- **Not counted as local**: the songs Nauta downloaded into a folder
  ([download folder](offline.md#download-folder-117)): the window gives the
  scan the paths of the offline index (`Window._own_files`), so a download
  folder inside a Music Folder does not show its songs twice.

- **The row mark** of a song on the phone says "Downloaded" for a download
  and "On this phone" for a file in a music folder (same icon,
  `offline_button.mark`).

# In the server's pages

Online, the server's answers get the local songs (`local_merge.Overlay`,
`local_online.Online`, called by `Reader.read` in the worker of the
request):

- **What the server has**: its whole album list (`getAlbumList2`
  `alphabeticalByName`, 500 a call, Navidrome's limit[^nd-lists], at most
  40 calls) and its artists, fetched once and kept 15 minutes. A local
  album is the server's when the MusicBrainz album id (`musicBrainzId` of
  the server's album[^nd-lists]) or the normalised album artist and name are
  the same; a local artist when the normalised name is. The others are
  *local only* and carry `merged: True`. A failure of these calls leaves
  the page with the server's music only (logged).
- **Albums**: local-only albums sort into the server's pages for Name and
  Artist (each page takes those up to its last album; the albums view
  counts only the server's albums for the next offset); with Recently
  Added they come after the last page (also the page that reaches the
  view's 2000 albums, `local_merge.MAX_ALBUMS`); Recently Played, Most Played, Liked
  and Random have none (no plays, likes or random order known for files).
  Where the server sorts otherwise (Navidrome sorts album artists without
  "The"), a page's end never falls below the one before, so a local album
  shows once, perhaps a few places off. The page ends are kept when the
  lists are fetched again, so a page read after the 15 minutes still gets
  the local albums since the page before. A failure while merging leaves
  the server's answer as it is.
- **Artists**: local-only artists sorted in by name. An artist page of the
  server gets the local-only albums of the artist of the same name.
- **Album page of the server**: its songs that are a file (the `Matcher`:
  recording id, else tags and duration) play from the file; the album's files
  the server does not have (a bonus track) are added in track order, with
  song count and length. Downloading the album leaves those files out
  (`offline_sync.Fresh` drops local songs): they are on the phone already
  and the server can't send them.
- **Search**: the local-only artists, albums and songs that hold every word
  are added after the server's, up to the same counts; they get at most half
  of each list, so they show also when the server's list is full.
- **A server's song that is a file** (album page, search, Liked Songs,
  playlist): noted in `LocalMusic.aliases` {server id: local id} for this
  session; a scan drops the aliases of files that changed. `Offline.downloaded`, `uri` and `playable` use the file (a
  download first), so it plays from the file, in Offline Mode too, and the
  row mark shows; the song keeps the server's id, so plays and likes go to
  the server's song. A queue restored after a restart streams until the
  song's page was shown again.
- A scan that found other songs reloads every loaded view of the main
  page (`MainPage.phone_changed`), not only those of the phone.

# Demo folder

`NAUTA_DEMO` gives the demo account a music folder of its own (not
`~/Music`): `demo_local.make_folder` writes the files listed in
`tests/data/demo/local.json` with GStreamer (sine tones, mono 8 kHz flac,
tags by `taginject`, a gradient `cover.png`): the local-only album *Tape
Hiss Summer* by *Juniper Static*, and two songs of the server's *Low Tide*
(matched by recording id) with a bonus track the server lacks. The store
screenshot `local-music` shows the local album (`release.toml`). The tests
make their files with the same `demo_local.make`.

# Hand-over

A song that is only a file on the phone can be liked, put into a playlist
and played; the server learns of it once it has the song (the owner's
decision in #116[^nauta-131]).

- **Kept on the phone** (`nauta/local_state.py` `LocalState`,
  `local-only.json` next to the account's outbox): `likes` {local id:
  song}, `plays` [{song, time}], `entries` {playlist id: [{key, after,
  song}]} where `after` is the server song the entry follows (None at the
  start, `END` when the playlist could not be read) and `key` names the
  entry for the page (`ENTRY`), so a remove or a new order still finds it
  after other entries came or went (a hand-over, another page). Song
  fields as the play history keeps them (no path). Loading drops items
  without a song id, so a damaged file can't stop the start.
- **Likes**: `Favourites.liked/set_liked` answer for a local id from the
  phone (songs only; a local album or artist keeps its insensitive heart,
  "Only on this phone, can't be liked yet"). Liked Songs adds them after
  the server's, as the music folders have them now. Now Playing's heart and
  the song menu's Add to Liked Songs work for them.
- **Playlists**: Add to Playlist adds the server's songs as before and
  keeps the local ones as entries, each after the server song before it in
  the chosen songs, else after the playlist's last song (read before the
  server's songs are sent, so they don't count as its last song). The
  playlist page shows them in their place (`LocalState.merged`), says how
  many there are ("1 song only on this phone" under the details), removes
  them with Undo on the phone (the server's index of a server song skips
  them) and keeps their place in a new order (`set_order`: each follows
  the server song before it; the server gets only its own order; entries
  the page didn't show stay as they were). Liked Songs with only local
  likes shows them, not "Nothing Liked Yet". Other
  devices see only the server's songs. New Playlist with some local songs
  makes the server playlist with its songs and keeps the local ones (not
  when the playlist waits in the outbox: the toast says so). A playlist of
  only local songs is not made yet (no New Playlist… then): #138.
- **Plays**: the player keeps a local song's play with its time.
- **Mark**: a song row of a local id has the `phone-symbolic` mark "Only on
  this phone" (a download or a file of a server song keeps "Downloaded" /
  "On this phone").
- **Finding the song on the server** (`Online.hand_over`, in the worker of
  a page read online): the waiting local ids (`LocalState.pending`) whose
  album the server has (`Overlay.server_album`) are looked for among that
  album's songs (`getAlbum`, the `Matcher`); each id once for each overlay,
  so a new scan, the server's lists read again (15 minutes) or a newly
  waiting id makes another search; ids whose album could not be read are
  looked for again on the next page. An album only on the phone costs no
  request. An error of the search is logged; the page still shows.
- **Handing over** (`nauta/local_handover.py`, main thread): likes go to
  `Favourites.set_liked` (through the outbox when offline), plays to the
  outbox with their time (`Sender.play(id, at)`) and to the smart
  downloads' history; playlist entries are inserted into the server's
  playlist after their server song (`insertions`, `insert` edits through
  the sender). When the playlist can't be read the entries wait again.

- **What a file only on the phone can't do** (the server has nothing to
  start from): Song Radio, Go to Album and Go to Artist are not in its
  song menu (a menu item has no tooltip to say why); a collection menu has
  no Album Radio or Go to Artist; the heart of a local album and artist is
  insensitive with the tooltip "Only on this phone, can't be liked yet",
  Artist Radio too ("Only on this phone, no radio yet"); the album's
  Download button is hidden (it is on the phone). Album, artist and lyrics
  pages of local ids are read from the phone also online (`Reader.read`),
  and the artist page asks no server for popular songs and similar
  artists.

# Still to do

What of #116 is not here:

- A playlist of only songs on the phone, made on the server once one of
  its songs is there: #138.
- Use without a server account (a second choice beside Connect on the first
  start): #132.
- Rescan on pull to refresh: Nauta has no pull to refresh yet.
- On the phone: scan time and memory for the owner's `~/Music`, a folder on
  the microSD card, and the time of the server's album list for a large
  library ([owner checks](owner-checks.md#local-music-116)).

# Tests

`tests/test_local_music.py`: tags of a flac file, an untagged and a broken
file, the scan (hidden, broken and non-audio files, only changed files read
again, skipped downloads, stop, embedded picture, the index on disk),
grouping, the match, `LocalMusic` in its thread (folder change, a folder
that is gone), the phone's library with local songs and a duplicate;
`tests/test_local_merge.py`: the overlay (albums the server has by id and
by name, local albums sorted into pages by name, by artist and after the
newest, artists, an artist page, an album page with a file and a bonus
track, search, Liked Songs and playlists noting their files) and
`Online` (the server's lists fetched once and again after 15 minutes, no
merge without files or when the lists fail);
`tests/test_local_state.py`: likes and plays on disk, a broken file,
playlist entries in their place, removal with Undo, a new order, the
hand-over and where its songs are inserted, `Online` searching the
server's album once and not for an album only on the phone;
`tests/test_local_ui.py`: a local song's menu, a local album's menu,
liking in Now Playing and Liked Songs with the mark, a playlist page with a
local entry (count, order, Undo), the hand-over through the demo server
(like, playlist entry at the start), Music Folders in Preferences, the phone's pages,
a local-only album after the server's, the demo's *Low Tide* playing its
file and showing the bonus track, and playing a local file. The audio files
are made by GStreamer at test time (`nauta/demo_local.py`). `conftest.py` makes the default Music folder
empty so no test scans the real `~/Music`.

[^nauta-116]: https://github.com/nexumia-de/nauta/issues/116
[^nauta-131]: https://github.com/nexumia-de/nauta/issues/131
[^nd-lists]: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/album_lists.go
