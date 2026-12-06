---
type: Concept
title: Offline listening
description: Albums, playlists and Liked Songs kept on the phone - what Download does, where the files and the index are, how collections are kept in sync, which network downloads use, what the server is asked for, and what the later offline issues add.
tags: [offline, downloads, sync, storage, navidrome, shared-code]
resource: ../nauta/offline.py
generated: { by: claude-code/2.1.332, at: 2026-12-02T04:00:00Z }
sources:
  - id: nauta-53
    resource: https://github.com/nexumia-de/nauta/issues/53
    title: Nauta, offline mode like Spotify (overview, decisions of 2026-11-30)
  - id: nauta-54
    resource: https://github.com/nexumia-de/nauta/issues/54
    title: Nauta, download albums, playlists and Liked Songs and keep them in sync
  - id: nauta-56
    resource: https://github.com/nexumia-de/nauta/issues/56
    title: Nauta, Offline mode - Downloaded filter, offline switch and playing without the server
  - id: nd-stream
    resource: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/stream.go
    title: Navidrome server/subsonic/stream.go (Stream, Download), main at c18b046 (2026-12-02)
  - id: nd-media-streamer
    resource: https://github.com/navidrome/navidrome/blob/c18b046/core/stream/media_streamer.go
    title: Navidrome core/stream/media_streamer.go (Stream.Serve), main at c18b046
---

# What it is

A **Download** button (`folder-download-symbolic`, tooltip "Download to
This Phone") in the header of every album, playlist and **Liked Songs**
page keeps all its songs on the phone. Tapping it again takes them off
at once; a toast offers Undo and the files go when the toast is gone.
Undo also brings back songs another removal took meanwhile; a song
whose file is gone by then is downloaded again. A collection
downloaded again before Undo stays as it is now.
Song rows show a small download mark wherever the song appears, and a
downloaded song plays from its file, with no request to the server.
The Download button is part of the row under Play and Shuffle, next
to like and "⋮" (all five buttons in one row did not fit 360 px).

Decisions (owner, delegated 2026-11-30, in nexumia-de/nauta#53)[^nauta-53]:

| | |
|---|---|
| Quality | Original (`download`, `format=raw`); presets come with #55 |
| Network | Wi-Fi only (not metered); `Account.download_on` is `wifi`, `home` or `any`; the preference comes with #55 |
| Collections | Album, playlist, Liked Songs; no single songs |
| Space | A download never starts when it would leave less than 500 MB free (the engine's `RESERVE`); no limit; used space and Remove All come with #55 |

What is **not** here yet, by issue: preferences and storage (#55), smart
downloads (#58). Done: plays and likes made offline (#57,
[outbox](outbox.md)); the Downloaded filter, Offline Mode and pages from
the phone (#56, [below](#offline-mode-and-the-phone-as-library)).

# Where things are

`$XDG_DATA_HOME/nauta/offline/<account>/` (in the Flatpak below
`~/.var/app/de.nexumia.Nauta/data/`; no new permission). `<account>`
is the first 16 characters of the SHA-256 of `user@server address`, so
another user or server has its own directory.

| Path | Content |
|---|---|
| `offline.json` | The index: collections (kind, id, name, song ids, playlist `changed` time) and songs (suffix, size, cover id, `done`) |
| `songs/<sha256 of the song id>.<suffix>` | The file, complete (written as `*.part` and renamed by the engine) |
| `collections/<hash>.json` | The page data of a collection (the album with `song`, the playlist with `entry`, Liked Songs as `song`/`album`/`artist`), including the songs' ReplayGain fields, for #56 |
| `covers/<hash>.png` | The cover once per cover id, 400 px |
| `lyrics/<hash>.json` | `getLyricsBySongId`'s `structuredLyrics`; an empty file where the server has none |
| `queue.json` | The engine's saved queue |

Song files are named from a hash, never from server data. The files
carry their own tags, so ReplayGain works as when streaming
([playback](playback.md)).

# Modules

| Module | Job |
|---|---|
| `offline_store` | The index: reference counts, snapshots, undo, stray files. Pure |
| `offline_extras` | Cover and lyrics saved with each finished song, one song at a time |
| `offline_sync` | What the server says a collection holds now (`Fresh`, `fetch`). Blocking |
| `offline_updates` | `Updates`: one sync at a time, collection after collection; a sync asked for meanwhile follows with its kinds |
| `offline_fetch` | The request for one song file, handed to the engine: `download`, else `stream` |
| `offline` | `Offline`: joins engine, index, connection, network and timer; signals `changed`, `problem` |
| `offline_button` | The Download button, the song row mark and the greyed rows while offline |
| `quiet` | Offline Mode for a router: no request at all |
| `stored` | The library as the phone holds it (the calls of `api.Subsonic`) |
| `reader` | Where a page reads: server or phone |

The engine is `phosh_toolkit`'s `Downloader`
([downloads](../../phosh-toolkit/docs/downloads.md)): two songs at a
time, saved queue, resume with `Range`, retry with backoff, room check.
It never sees an address or credentials: `offline_fetch.Source.open`
makes the request through the account's connection.

# What the server is asked

- `download?id=<song>&format=raw` as a `POST`, credentials in the form
  body like every call. Navidrome serves the file with
  `http.ServeContent` (`Range`, `Last-Modified`) when it is not
  converted[^nd-media-streamer], so a broken download goes on where it
  stopped. The announced length is checked against the `size` of the
  song's metadata.
- Where `EnableDownloads` is off, `download` answers a Subsonic error 50
  "downloads are disabled" with HTTP 200 and JSON[^nd-stream]. Nauta
  then asks `stream?id=<song>&format=raw` for this and every later
  song, and tells the user once ("The server doesn't allow downloads.
  Songs are saved through streaming instead."). A JSON answer of
  `stream` is an error too (a song gone, a changed password), never
  the song's file.
- Converted formats (`format=opus&bitrate=…`, answered without `Range`
  and with an estimated length) come with the quality setting (#55); the
  engine's `Job.resumable=False` and `estimate` are for them.
- Per song once it is on the phone: `getCoverArt` (400 px) and
  `getLyricsBySongId`, one song at a time so the pages' calls are not
  held up.

# Keeping in sync

`Offline.sync()` (run by `offline_updates.Updates`) reads every
downloaded collection and applies the
difference: new songs are queued, songs no collection holds any more
are deleted. A song held by several collections is stored once and goes
with the last one.

- **Playlists**: `getPlaylist`; the songs are read only when its
  `changed` time or name differs from the stored one (always when the
  server sends no `changed`). Editing a playlist in Nauta syncs the playlists at once.
- **Albums**: `getAlbum`; songs added, or replaced on the server (a new
  size or suffix), follow.
- **Liked Songs**: `getStarred2`; liking or unliking a song in Nauta
  syncs Liked Songs (only) at once.
- When: at start, when downloads become allowed, after editing a
  playlist or a like, and every 6 hours while the app runs (it runs in
  the background while music plays).
- A collection the server no longer has (error 70) is kept as it is: a
  mistaken deletion on the server does not empty the phone. A network
  error ends the sync; the next one catches up.
- On start, files in `songs/` that the index does not hold (a removal
  whose toast was never dismissed, a crash) are deleted, but not while
  an index that could not be read is kept as `offline.bad`: its songs
  may be downloaded again, in that run or a later one, and are then
  found on disk.
- Signing out (also from the preferences) closes `Offline`; the next
  sign-in opens the downloads of the account signed in.

# Network

`download_network.allowed(policy, available, metered, route)`:
`Offline.update_network()` runs it whenever the route changes, the
network watcher or the metered flag changes, and tells the engine
(`set_allowed`). The network monitor is asked only for the `wifi`
policy: in the Flatpak its first use goes through the network portal,
which kept the demo (policy `any`, screenshots in CI) from showing a
window where no portal answers. Not allowed: running downloads stop at the next chunk
and keep their parts; the button says what it waits for: "Waiting for
Wi-Fi", "Waiting for the home network" (policy `home`) or "Waiting for
the server" (no route, no network). While the
engine is `blocked` (signed out, certificate, proxy login) the button
shows the warning state, not the spinner. Streaming is
not affected.

# Playing

`Player._start` asks `Offline.uri(song id)`; a downloaded song gets a
`file://` URI instead of the media proxy's. A downloaded song also
plays when the route is not resolved yet; plays are kept for later while
the server cannot be reached ([outbox](outbox.md)).

# Offline Mode and the phone as library

(#56.) One rule: the code that copes with a missing server copes with
Offline Mode too.

- **Offline Mode** (main menu `app.offline-mode`, Preferences → Offline,
  `Account.offline_mode`, kept across restarts): `quiet.Quiet` is a mixin
  of `Connection` and `Downloads`. While quiet, the route is `offline`
  (error "Offline Mode is on"), `resolve` and `call` answer with that
  error at once and `forward` (the media proxy) refuses, so no request
  leaves the app: not for pages, covers, lyrics, scrobbles, downloads or
  the outbox, which keeps plays and likes ([outbox](outbox.md)). Ending
  it resolves the route again and the outbox is sent.
- **No connection** (neither address answers): the same route, no flag.
  `MainPage` shows an `AdwBanner`: "Offline · Playing downloads" with
  **Try Again**; with Offline Mode "Offline Mode · Playing downloads"
  with **Go Online**. Without downloads the banner says what went wrong,
  as before. A page that asked the server a moment before the connection
  was lost reads the phone instead of showing an error
  (`Reader.read`), when there are downloads.
- **Pages read through `Window.read`** (`reader.Reader`): from
  `nauta.api.Subsonic`, or from `stored.Stored` while offline or when a
  page's **Downloaded** toggle is on. `Stored` builds its index from the
  collections' page data (`collections/*.json`) of songs that are
  finished: the albums with a song on the phone (also an album only a
  playlist brought: its songs on the phone), the artists of those albums,
  playlists as downloaded, Liked Songs (the liked ids when known, else
  as downloaded), search over title, artist and album (every word must
  occur), lyrics and covers saved with the songs. Albums are listed by
  name: the server's orders need its play counts, so the sort button is
  hidden. A downloaded album or playlist page shows its songs as
  downloaded, the ones not on the phone yet greyed out.
- **Downloaded toggle**: a button in the header of the main page (one
  state for Albums, Artists and Playlists), of search and of Liked Songs.
  Offline it is on and cannot be turned off.
- **Greyed out**: while offline a song row that is not downloaded gets
  `dim-label`, the tooltip "Not downloaded" and cannot be activated
  (`offline_button.availability`). The player skips such songs for next,
  previous, the end of a song, Play and Shuffle; the restored queue starts
  at the first downloaded song; a play with none downloaded says so
  ("None of these songs is downloaded").
- **Not available offline**: Find New Music (the menu item and the
  button of an empty search are off), Song Radio and the album's Radio
  (menu items off), the artist page's Artist Radio, Popular and Fans Also
  Like (rows with the tooltip "Not available offline"). A GTK menu item
  has no tooltip: it is only greyed. The Download button says "Go online to
  download" for something that is not downloaded.
- **Covers** come from the cover saved with each song (400 px), also for
  other sizes; a cover that is not saved stays the placeholder.
- A downloaded song plays from its file online too (since #54); scrobbles
  and Now Playing go to the server as always.
- Not changed: the player has no gapless mode of its own; the file and
  the proxy URL are both handled by playbin like before.

# Demo and tests

`nauta.demo.DemoServer` serves `download` (and `stream`) with
`downloads_enabled` to switch it off, gives songs a `size`, and gives
playlists a `changed` time that moves with every edit. `NAUTA_DEMO`
uses a temporary downloads directory and `download_on = "any"`; the
app action `app.download-album('<id>')` downloads an album for
screenshots (`release.toml` shot `downloaded-album`); `app.offline-mode` switches
Offline Mode, `app.go-offline-with('<album id>')` downloads an album and
then switches it on (shot `offline`).

- `tests/test_offline_store.py`: reference counts, undo, replaced
  files, a broken index, stray files, hashed names.
- `tests/test_offline.py`: the real engine and connection against the
  demo server: an album, request bodies, a shared song, removal and
  undo, a changed playlist, Liked Songs following likes, the `stream`
  fallback, a metered network, a restart, cover and lyrics, a missing
  song.
- `tests/test_stored.py`: the phone as library (albums, artists,
  playlists, Liked Songs, search, lyrics, covers), a connection that
  starts in Offline Mode sends nothing and is resolved again when it
  ends.
- `tests/test_offline_mode.py`: Offline Mode through the real widgets
  (no request reaches the demo server while the albums, artists,
  playlists, search, an album, playing and the lyrics are used), greyed
  rows, the Downloaded toggle, the banner of a lost connection, the
  artist page; `tests/test_player.py`: skipping songs and the restored
  queue offline.
- `tests/test_offline_ui.py`, `tests/test_player.py`: the button, the
  marks, playing from the file, signing out, row marks letting go of
  the manager (rows are removed, never destroyed: the marks follow
  `changed` through a weak reference).

# Not verified

- Against a real Navidrome: `Range` and `Last-Modified` of `download`,
  that the stored `size` equals the file's length after a tag edit
  without a rescan (a mismatch fails that song as "size"), and the
  error answer with `EnableDownloads` off (read from the source, the
  demo imitates it).
- On the phone: the metered flag through the network portal in the
  Flatpak, a large playlist at home and on mobile data, a full disk
  ([owner checks](owner-checks.md#download-a-large-playlist-54)).
- On the phone (#56): flight mode, screen off, a downloaded playlist with
  the lock-screen controls ([owner checks](owner-checks.md#offline-mode-on-the-phone-56));
  the real Navidrome's data in the page snapshots (the demo's shapes were
  used).

[^nauta-53]: https://github.com/nexumia-de/nauta/issues/53#issuecomment-7279157929
[^nauta-54]: https://github.com/nexumia-de/nauta/issues/54
[^nd-stream]: Navidrome server/subsonic/stream.go
[^nd-media-streamer]: Navidrome core/stream/media_streamer.go
