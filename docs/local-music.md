---
type: Concept
title: Local music
description: Songs from folders on the phone in the library - the Music Folders setting, the scanner and its index, how albums are grouped, how a file is matched with a song the phone or the server has, how the phone's and the server's pages and the player use them, the demo folder, the use without a server account, likes, playlist entries, plays and playlists of songs only on the phone and their hand-over to the server (also for the account's own downloads), and what of issue 116 is still to do.
tags: [local-music, library, scanner, gstreamer, flatpak, offline]
resource: ../nauta/local_music.py
generated: { by: claude-code/2.1.332, at: 2026-12-23T02:00:00Z }
sources:
  - id: nauta-116
    resource: https://github.com/nexumia-de/nauta/issues/116
    title: Nauta, local music from folders on the phone in the library (decided by the owner on 2026-12-17)
  - id: nauta-132
    resource: https://github.com/nexumia-de/nauta/issues/132
    title: Nauta, use Nauta without a server account
  - id: nauta-131
    resource: https://github.com/nexumia-de/nauta/issues/131
    title: Nauta, likes, playlist entries and plays for songs only on the phone (the owner's decision of 2026-12-17 in #116)
  - id: toolkit-folders
    resource: ../../phosh-toolkit/docs/folders.md
    title: phosh-toolkit, Folders the user chooses
  - id: nd-lists
    resource: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/album_lists.go
    title: Navidrome server/subsonic/album_lists.go at c18b046 (getAlbumList2 size at most 500) and helpers.go (AlbumID3 musicBrainzId is the MusicBrainz album id)
  - id: nd-dates
    resource: https://github.com/navidrome/navidrome/blob/c18b046/model/metadata/map_mediafile.go
    title: Navidrome model/metadata/map_mediafile.go (mapDates), model/mediafile.go and server/subsonic/helpers.go (buildAlbumID3) at c18b046 (the dates of an album)
---

# What is done

Songs the user has as files appear in Nauta's library next to the
server's music[^nauta-116]. The first part made the folders, the scan and
the phone's pages; the second the merge into the server's pages and the
demo folder; the third the [use without a server](#without-a-server); the
fourth the likes, playlist entries and plays of local songs and their
[hand-over](#hand-over) to the server.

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
  MusicBrainz recording and album id, the year the album first came out
  (`original_year`: `ORIGINALDATE` or `ORIGINALYEAR` of flac, ogg and opus,
  `TDOR`, `TORY` or `TXXX:originalyear` of mp3; not read from m4a, 0 when
  there is none) and an embedded picture. A file that is
  not readable audio is kept in the index with no tags and is not read again
  until it changes.
- **Index**: `$XDG_CACHE_HOME/nauta/local/local.json`, `{path: {size, mtime,
  tags, cover}}`: only new and changed files are read again, and once those
  with an album id that an earlier version read without `original_year`;
  one that cannot be read then keeps its entry and is tried again; removed
  files go. The picture of an album is `cover.jpg`, `folder.jpg`, `cover.png`,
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
  offline "On this phone only while offline") and while offline. A local
  album or artist that is also a downloaded one (the same match as
  [with the server's](#in-the-servers-pages), `local_merge.same_albums` and
  `same_artists`) joins it (#226): one album, whose page adds the files the
  download lacks in track order, also when only a playlist brought the
  album. The songs keep their local album and artist ids; `Stored` answers
  those with the joined album or artist. A song of the album that is not
  downloaded yet but is a file plays from the file. Files saved with a
  downloaded page (it showed them when Download was tapped) are read from
  the scan instead (`local_merge.without_files`), and only while their
  album still is this one. Online, `Reader.read`
  asks the server for a local album or artist its lists have
  (`Overlay.server_id`), since the phone may hold only a part of it; if
  that fails, the phone answers. A scan
  that found other songs reloads the loaded views of the phone
  (`MainPage.phone_changed`; the server's: [below](#in-the-servers-pages)). The row mark
  says "On this phone" for them.
- **Playing**: `Offline.uri()` gives the file's `file://` URI for a local
  song, `Offline.downloaded()` and `playable()` are true while the file is
  there, so it plays in Offline Mode and without any server. A play of a
  song only on the phone is kept on the phone and scrobbled after the
  [hand-over](#hand-over).
- **Not counted as local**: the songs Nauta downloaded into a folder
  ([download folder](offline.md#download-folder-117)): the window gives the
  scan the paths of the offline index (`Window._own_files`), so a download
  folder inside a Music Folder does not show its songs twice. In the use
  without a server they are ordinary local songs; what was done with them
  there is [handed over by the index](#the-accounts-own-downloads).

- **The row mark** of a song on the phone says "Downloaded" for a download
  and "On this phone" for a file in a music folder (same icon,
  `offline_button.mark`).

# Albums of one name

An artist's self-titled albums of 1994 and 2001 are two (#228), a reissue
of one of them is not, though it has a MusicBrainz album id of its own as
well. So artist and name do not join two albums that both have an album id
when the ids differ **and** the years do (`local_merge._namesakes`, online
and offline):

- When both say when the album first came out (`originalReleaseDate` of the
  server's album, `original_year` of the files when they agree: those of a
  compilation may each have their own), those years decide.
- Else they are two when no year of the one (year, original year, release
  year) is a year of the other. Navidrome's `year` is the original year where
  it knows it, and `releaseDate` that of the edition[^nd-dates].
- Without an id or a year on one side the name joins them, as before. That
  includes an album only a downloaded playlist brought: its songs do not
  name the album id.
- Of several albums that may be the one, one with a year in common wins.

A reissue in m4a, or one without the original year in its tags, whose
other edition is on the server is therefore an album of its own.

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
  the same, except [another album of that name](#albums-of-one-name); a
  local artist when the normalised name is (a name of symbols
  only, "÷", is compared as it is). The others are
  *local only* and carry `merged: True`.
- **Albums**: local-only albums sort into the server's pages for Name and
  Artist (each page takes those up to its last album; the albums view
  counts only the server's albums for the next offset); with Recently
  Added they come after the last page (also the page that reaches the
  view's 2000 albums, `local_merge.MAX_ALBUMS`); Recently Played, Most Played, Liked
  and Random have none (no plays, likes or random order known for files).
  They sort as [Navidrome's own](subsonic-api.md#order)
  (`server_order.Order`, #146): the server's items by the `sortName` it
  sends, the local ones by their name changed the same way, without the
  articles in `ignoredArticles`; a local album of an artist the server has
  by that artist's `sortName`. Sort tags of the files are not read, and a
  local album never counts as a compilation. Where the server sorts
  otherwise (natural sorting, another server), a page's end never falls
  below the one before, so a local album shows once, perhaps a few places
  off. The page ends are kept when the
  lists are fetched again, so a page read after the 15 minutes still gets
  the local albums since the page before. A failure while merging leaves
  the server's answer as it is.
- **Artists**: local-only artists sorted in the same way, those Navidrome
  would list under # before A. An artist page of the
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
  top; a scrolled list behind another tab or page takes them when it is shown
  again, because GTK then focuses a card and scrolls to it, which was the top
  when albums had come in above, #164), search results and open album and artist pages are shown again at the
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
  may still be set up); the hearts of albums and artists, Lyrics, Artist
  Radio, Popular and Fans Also
  Like; Preferences but General without Streaming Quality. Refresh Library
  stays: it scans the music folders. Song and album menus have Go to Album and
  Go to Artist, which open the phone's pages.
- **Likes**: a song is liked in its menu and in Now Playing, as any song only
  on the phone ([hand-over](#hand-over)). The **Playlists** view holds
  Liked Songs and the [phone's playlists](#phone-playlists), without the
  "Only on this phone" mark, since everything is; Add to Playlist… and New
  Playlist… work without a request.
- **Empty library**: "Looking for Music" while the scan runs
  (`LocalMusic.scanning`, signal "scanned"), then "No Music Yet" with a button to
  the Music Folders; a folder added there shows "Looking for Music" again.
  Coming back to the window with no songs yet scans again, so
  songs copied meanwhile show.
- **A server added later**: Preferences → General → Server → *Connect to a
  Server…* opens the setup page on top of the library (back changes nothing).
  After the sign-in `Window.show_library` closes the library of the use without
  a server and opens the account's; `local_online` merges the server's music as
  for any account. What plays goes on: a local song keeps its id. The likes,
  plays and playlists kept so far (`offline/without-server/local-only.json`) move into
  the account's `local-only.json` (`LocalState.adopt`, at every start of an
  account's library while that file is there) and go to the server like any
  other. The old file is removed only once the new one is written; doing it
  again adds nothing twice. If either fails (disk full), nothing is taken
  over until the next start: plays handed over while the old file stays
  would be sent twice.

Tests: `tests/test_without_server.py`. It counts the requests of the HTTP
clients made during the test (windows of earlier test files in the same process
may still ask their demo servers) and uses the demo server; no real device or
server was used. The [account's own downloads](#the-accounts-own-downloads) are
tested there from the download to the hand-over, online and offline.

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
  them with Undo on the phone, also together with server songs
  ([selection](library.md#selection); the server's index of a server song
  skips them) and keeps their place in a new order (`set_order`: each follows
  the server song before it; the server gets only its own order; entries
  the page didn't show stay as they were). Liked Songs with only local
  likes shows them, not "Nothing Liked Yet". Other
  devices see only the server's songs. New Playlist with some local songs
  makes the server playlist with its songs and keeps the local ones (see
  the [phone's playlists](#phone-playlists), which also hold them while the
  server can't be reached).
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
  Since #118 the search also runs when the server's lists were read, and
  looks for the songs [uploaded](uploads.md#after-the-upload) meanwhile.
- **Handing over** (`nauta/local_handover.py`, main thread): likes go to
  `Favourites.set_liked` (through the outbox when offline), plays to the
  outbox with their time (`Sender.plays`) and to the smart downloads'
  history, each file written once (after months without a server it can be
  thousands); playlist entries are inserted into the server's
  playlist after their server song (`insertions`, `insert` edits through
  the sender). The entries leave the phone only once the playlist was read
  (`LocalState.take`), so closing the app before that loses nothing; the
  entries that stay and came after a handed-over song now follow it, so the
  order shown stays. A like or an insert the server answers with an error
  waits on the phone again (`restore`), for the next overlay. What waits in
  the outbox follows [its rules](outbox.md): a refusal there drops it.
  From `take` until the server has the song neither side lists it, so pages
  read the playlist [after that](outbox.md#playlist-edits-and-the-conflict-rule)
  (#167), and the hand-over reads it after earlier edits on their way: a
  song keeps its place after one the server gets a moment later.

## The account's own downloads

After Sign Out and Use Without a Server the songs an account downloaded into
a music folder are local songs like any other. When the user signs in to that
account again its scan leaves them out, so `Online.hand_over` never finds
them (#160). The offline index knows them: `Store.own_files` maps each file
the app wrote to the server's song, `Store.described` gives that song from the
page data of its collection (without page data, what the index knows), and
`local_handover.hand_over_downloads` hands over what waits for their ids. No
request looks for them, so it works offline too: likes and plays go to the
outbox, and a [phone's playlist](#phone-playlists) gets the server's songs
(`on_server`) and is made at the next connection.

It runs at each start of an account's library. The songs are looked up at once
(`own_downloads`), because a sync may take one out of the index a moment
later; they are handed over once `Favourites.load` has answered or failed: the
answer replaces the list of likes, and a like sent before it would be missing
in it. A download that is played or liked under its local id after that (a
queue that went on through the sign-in) is handed over at the next start.

## What a file only on the phone can't do

- **Left out**, because the server has nothing to start from: Song Radio,
  Go to Album and Go to Artist are not in its song menu (a menu item has no
  tooltip to say why); a collection menu has
  no Album Radio or Go to Artist; the heart of a local album and artist is
  insensitive with the tooltip "Only on this phone, can't be liked yet",
  Artist Radio too ("Only on this phone, no radio yet"); the album's
  Download button is hidden (it is on the phone). Album, artist and lyrics
  pages of local ids are read from the phone also online (`Reader.read`),
  and the artist page asks no server for popular songs and similar
  artists.

## Phone playlists

A playlist of only songs on this phone stays on the phone until one of its
songs is on the server (the owner's decision in #116; #138).

- **Kept** in `local-only.json` (`nauta/phone_playlists.py`, part of
  `LocalState`): `playlists` {id: {name}} with ids `local-pl:…`, their songs
  in `entries` under that id, all with `after` None. The key is new and
  missing in older files, which open as before.
- **Shown** after the server's playlists in Playlists and in the Add to
  Playlist dialog with the `phone-symbolic` mark "Only on this phone", also
  offline and with the toggle On This Phone; the page says "Only on this
  phone" and has no Download. Rename, a new order and Remove act on the
  phone at once; Delete Playlist too, with Undo instead of a question.
- **New Playlist…** makes one on the phone when a chosen song is only there
  or there is no server; an empty one next to a server is the server's.
- **Made on the server** (`local_handover.make_on_server`: `createPlaylist`
  with the songs the server has, then the others become local entries after
  the server song before them) when the hand-over finds one of its songs, or
  when a song of the server is added to it. While the server can't be
  reached that song waits in the phone's playlist, and `make_waiting` makes
  it at the next connection. A refusal leaves the playlist on the phone; it
  is tried again with the next connection or search.
- **Changed meanwhile**: a playlist is made once at a time; a song added, a
  new order or name while the request runs is sent after it, as is a song the
  search finds meanwhile (uploads arrive one by one). An open page reads the
  server's playlist only once it has these changes: the next move of a row
  saves the list as the page shows it. A playlist deleted meanwhile is
  deleted on the server. An open page, a dialog and an
  Undo go on with the server's id (`LocalState.current`, for this session).
- **Not covered**: when the server made the playlist but its answer was
  lost, the next try makes a second one (the outbox has the same gap).

# Still to do

What of #116 is not here:

- On the phone: scan time and memory for the owner's `~/Music`, a folder on
  the microSD card, and the time of the server's album list for a large
  library ([owner checks](owner-checks.md#local-music-116)).

# Tests

`tests/test_local_music.py`: tags of a flac file, an untagged and a broken
file, the scan (hidden, broken and non-audio files, only changed files read
again, skipped downloads, stop, embedded picture, the index on disk),
grouping, the match, `LocalMusic` in its thread (folder change, a folder
that is gone), the phone's library with local songs, a duplicate and albums
and artists that join the downloaded ones;
`tests/test_local_merge.py`: the overlay (albums the server has by id and
by name, local albums sorted into pages by name, by artist and after the
newest, artists, an artist page, an album page with a file and a bonus
track, search, Liked Songs and playlists noting their files) and
`Online` (the server's lists read once and again after 15 minutes, no
merge without files or when the lists fail, no page waiting for them, the
minute after a failure, `forget()`, Offline Mode and Sign Out);
`tests/test_server_order.py`: local-only artists and albums beside the
server's sort names, articles, accents, # and [Unknown], sort tags,
compilations, a server that is not Navidrome, page by page, and through the demo server, which sorts like
Navidrome; the orders expected come from its source, no real server was
asked;
`tests/test_local_state.py`: likes and plays on disk, a broken file,
the likes, plays and playlists of the use without a server taken over,
the phone's playlists (on disk, order, Undo, made on the server, changed or
deleted meanwhile, a file without them),
playlist entries in their place, removal with Undo, a new order, the
hand-over (entries that stay keep their place, a song the server did not
take) and where its songs are inserted, `Online` searching the
server's album once and not for an album only on the phone;
`tests/test_local_pages.py`: the lists held back while the pages open, then
merged into the views, the open pages and the search, Liked Songs noting
their files, the place kept, a scan and Refresh Library;
`tests/test_local_ui.py`: a local song's menu, a local album's menu,
liking in Now Playing and Liked Songs with the mark, a playlist page with a
local entry (count, order, Undo), the hand-over through the demo server
(like, playlist entry at the start), the phone's playlists (made through the
demo server by the hand-over, by an added song and after being offline; a
refusal; a row moved before the page read the new playlist; a song added
while it is made; the cover), a page read while a hand-over or the outbox
is under way, Music Folders in Preferences, the phone's pages,
a local-only album after the server's, the demo's *Low Tide* playing its
file and showing the bonus track, and playing a local file. The audio files
are made by GStreamer at test time (`nauta/demo_local.py`). `conftest.py` makes the default Music folder
empty so no test scans the real `~/Music`.

[^nauta-132]: https://github.com/nexumia-de/nauta/issues/132
[^nauta-116]: https://github.com/nexumia-de/nauta/issues/116
[^nauta-131]: https://github.com/nexumia-de/nauta/issues/131
[^nd-lists]: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/album_lists.go
[^nd-dates]: Navidrome, map_mediafile.go, mediafile.go and helpers.go at `c18b046`.
