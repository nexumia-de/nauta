---
type: Concept
title: Local music
description: Songs from folders on the phone in the library - the Music Folders setting, the scanner and its index, how albums are grouped, how a file is matched with a song the phone or the server has, how the phone's and the server's pages and the player use them, the demo folder, the use without a server account, and what of issue 116 is still to do.
tags: [local-music, library, scanner, gstreamer, flatpak, offline]
resource: ../nauta/local_music.py
generated: { by: claude-code/2.1.332, at: 2026-12-22T20:20:00Z }
sources:
  - id: nauta-116
    resource: https://github.com/nexumia-de/nauta/issues/116
    title: Nauta, local music from folders on the phone in the library (decided by the owner on 2026-12-17)
  - id: nauta-132
    resource: https://github.com/nexumia-de/nauta/issues/132
    title: Nauta, use Nauta without a server account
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
demo folder; the third the [use without a server](#without-a-server). Likes,
playlists and plays of local songs follow (see [still to do](#still-to-do)).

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
  with the library (each start), when the folder list changes and with
  [Refresh Library](#refresh-library); a request while one runs makes
  another follow.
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
  that found other songs reloads the loaded views of the phone
  (`MainPage.phone_changed`; the server's: [below](#in-the-servers-pages)). The row mark
  says "On this phone" for them.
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

- **The row mark** of a song on the phone says "Downloaded" for a download
  and "On this phone" for a file in a music folder (same icon,
  `offline_button.mark`).

# In the server's pages

Online, the server's answers get the local songs (`local_merge.Overlay`,
`local_online.Online`, called by `Reader.read` in the worker of the
request):

- **What the server has**: its whole album list (`getAlbumList2`
  `alphabeticalByName`, 500 a call, Navidrome's limit[^nd-lists], read
  until an empty answer, since another server may answer fewer a call; at
  most 40 calls) and its artists, read
  [in the background](#the-servers-lists-come-in-the-background) and kept 15
  minutes. A local
  album is the server's when the MusicBrainz album id (`musicBrainzId` of
  the server's album[^nd-lists]) or the normalised album artist and name are
  the same; a local artist when the normalised name is. The others are
  *local only* and carry `merged: True`.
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
  the server does not have (a bonus track; a file that is a song of another
  server album, e.g. a compilation, still counts) are added in track order, with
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
- A scan that found other songs changes only the local items in the
  Albums and Artists views (`local_pages.scanned`): no request to the server
  when its lists are there, and the list keeps the place it is scrolled to. A
  search is made again.

## The server's lists come in the background

Since #134 no page waits for the server's lists (up to 41 calls; before,
the first page waited for them and held all others on a lock):

- `Online.answer` gives the server's answer as it is while there are no
  lists yet, and starts reading them in a thread of their own
  (`local-lists`, not one of the six workers that pages and covers share).
- When they are there, `local_pages.attach` merges what is shown, without
  asking the server again: the Albums and Artists views take the local items
  between the server's (`library.View.merge_local`, `widgets.update_store`:
  only those rows change, so the place stays; a list at its top stays at the
  top), search results and open album and artist pages are shown again at the
  same place, and the songs of an open playlist or of Liked Songs are noted as
  files (`Favourites` asks the server for Liked Songs itself, so
  `LikedPage` notes them, also when it loads later). A view still reading its
  pages does it after the last one.
- **After 15 minutes** the next page starts a new reading, and all pages use
  the old lists until it ends. The views shown are left as they are: they may
  lack an album that is new on the server, whose local copy would vanish.
- **After a failure** the lists are not asked for again for a minute
  (`BACK_OFF`); then the next page starts it. Pages show the server's music
  only, or the old lists, meanwhile.
- **Offline Mode and Sign Out** end the reading before its next call.

What the tests do not show: how long the lists take on a phone with a large
library ([owner checks](owner-checks.md#local-music-116)).

## Refresh Library

The main menu's **Refresh Library** (F5, Ctrl+R; `Window.refresh`) reads the
loaded views and the open page again, scans the music folders and calls
`Online.forget()`: the lists are read again at once, also within the minute
after a failure, and merged when they come. GTK has no pull to refresh, and
a gesture of our own would compete with the scrolling, so it is a menu item.

# Without a server

The first start offers **Use Without a Server** below Connect
(`SetupPage.without`)[^nauta-132]: Nauta is then a plain player for the songs in
the Music Folders.

- **The choice** is `Account.without_server` in `account.json` (new, off when
  missing, so older files open unchanged). `Connection.signed_in_as` clears it;
  a sign-out does not set it, the setup page offers the choice again.
- **No requests**: `Connection.serverless` makes `nauta.quiet.Quiet` silent
  as Offline Mode does (`silent`): the state stays "offline" and every call,
  route search and stream is refused with "No server is set up", also when
  addresses of an earlier account are still saved. MeTube and MusicBrainz are
  quiet too (`Window._quiet_others`). A late 401 for the account signed out
  before is ignored (`Connection.unauthorized`), it would bring setup back.
  `Connection.signed_in` is false even when the keyring still holds an earlier
  password. The choice ends Offline Mode, whose switch is not offered here.
- **The library** is the phone's (`Reader.phone`, `stored.Stored`), as in
  Offline Mode. The offline manager runs on a directory of its own
  (`offline/without-server`) and ignores a download folder saved for an
  earlier account.
- **What is left out**, because it needs a server or says nothing here: the
  offline banner, the route under the title, the Downloaded toggle and the row
  mark (everything is on the phone); Offline Mode, Find New Music and Devices in
  the menu; the player bar's Devices button (an earlier account's sync service
  may still be set up); hearts, Lyrics, Artist Radio, Popular and Fans Also
  Like; Preferences but General without Streaming Quality. Refresh Library
  stays: it scans the music folders. The **Playlists** view is hidden: Liked
  Songs and playlists can't hold a local song yet; show it again with
  #131 and #138 (`MainPage`). Song and album menus have Go to Album and Go to
  Artist, which open the phone's pages.
- **Empty library**: "Looking for Music" while the scan runs
  (`LocalMusic.scanning`, signal "scanned"), then "No Music Yet" with a button to
  the Music Folders; a folder added there shows "Looking for Music" again.
  Coming back to the window with no songs yet scans again, so
  songs copied meanwhile show.
- **A server added later**: Preferences → General → Server → *Connect to a
  Server…* opens the setup page on top of the library (back changes nothing).
  After the sign-in `Window.show_library` closes the library of the use without
  a server and opens the account's; `local_online` merges the server's music as
  for any account. What plays goes on: a local song keeps its id.

Tests: `tests/test_without_server.py`. It counts the requests of the HTTP
clients made during the test (windows of earlier test files in the same process
may still ask their demo servers) and uses the demo server; no real device or
server was used.

# Demo folder

`NAUTA_DEMO` gives the demo account a music folder of its own (not
`~/Music`): `demo_local.make_folder` writes the files listed in
`tests/data/demo/local.json` with GStreamer (sine tones, mono 8 kHz flac,
tags by `taginject`, a gradient `cover.png`): the local-only album *Tape
Hiss Summer* by *Juniper Static*, and two songs of the server's *Low Tide*
(matched by recording id) with a bonus track the server lacks. The store
screenshot `local-music` shows the local album (`release.toml`). The tests
make their files with the same `demo_local.make`.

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

What of #116 is not here:

- Local likes, local playlist entries (with their position after a server
  entry) and local plays with hand-over to the server when a song is
  matched; the marks "only on this phone" and "3 songs only on this
  phone": #131.
- The place of local-only artists beside names with "The" and sort names:
  #146.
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
`Online` (the server's lists read once and again after 15 minutes, no
merge without files or when the lists fail, no page waiting for them, the
minute after a failure, `forget()`, Offline Mode and Sign Out);
`tests/test_local_pages.py`: the lists held back while the pages open, then
merged into the views, the open pages and the search, Liked Songs noting
their files, the place kept, a scan and Refresh Library;
`tests/test_local_ui.py`: Music Folders in Preferences, the phone's pages,
a local-only album after the server's, the demo's *Low Tide* playing its
file and showing the bonus track, and playing a local file. The audio files
are made by GStreamer at test time (`nauta/demo_local.py`). `conftest.py` makes the default Music folder
empty so no test scans the real `~/Music`.

[^nauta-132]: https://github.com/nexumia-de/nauta/issues/132
[^nauta-116]: https://github.com/nexumia-de/nauta/issues/116
[^nd-lists]: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/album_lists.go
