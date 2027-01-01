---
type: Concept
title: Offline listening
description: Albums, playlists and Liked Songs kept on the phone - what Download does, where the files and the index are, how collections are kept in sync, the download settings (quality, networks, space limit, storage, Remove All), what the server is asked for, and what the later offline issues add.
tags: [offline, downloads, sync, storage, navidrome, shared-code]
resource: ../nauta/offline.py
generated: { by: claude-code/2.1.332, at: 2026-12-06T12:00:00Z }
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
  - id: nauta-82
    resource: https://github.com/nexumia-de/nauta/issues/82
    title: Nauta, play cache
  - id: nauta-117
    resource: https://github.com/nexumia-de/nauta/issues/117
    title: Nauta, download folder with readable names
  - id: nauta-55
    resource: https://github.com/nexumia-de/nauta/issues/55
    title: Nauta, download settings and storage (quality, mobile data, space limit, remove all)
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
downloaded again before Undo stays as it is now. A playlist comes back
with the edits made in Nauta meanwhile ([outbox](outbox.md#playlist-edits-and-the-conflict-rule)).
Song rows show a small download mark wherever the song appears, and a
downloaded song plays from its file, with no request to the server.
The Download button is part of the row under Play and Shuffle, next
to like and "⋮" (all five buttons in one row did not fit 360 px).

Decisions (owner, delegated 2026-11-30, in nexumia-de/nauta#53)[^nauta-53]:

| | |
|---|---|
| Quality | Original (`download`, `format=raw`) unless the user picks a preset ([settings](#download-settings-55)) |
| Network | Wi-Fi only (not metered) unless the user allows mobile data or restricts to home |
| Collections | Album, playlist, Liked Songs; no single songs |
| Space | A download never starts when it would leave less than 500 MB free (the engine's `RESERVE`); no limit unless the user sets one |

Done: the download folder (#117, [below](#download-folder-117)) and the play cache (#82, [below](#play-cache-82)). Done: plays
and likes made offline (#57, [outbox](outbox.md)); the download settings
(#55, [below](#download-settings-55)); the Downloaded filter, Offline
Mode and pages from the phone (#56,
[below](#offline-mode-and-the-phone-as-library)); [smart
downloads](smart-downloads.md) (#58): one more collection of the index,
kind `smart`.

# Where things are

`$XDG_DATA_HOME/nauta/offline/<account>/` (in the Flatpak below
`~/.var/app/de.nexumia.Nauta/data/`; no new permission). `<account>`
is the first 16 characters of the SHA-256 of `user@server address`, so
another user or server has its own directory.

| Path | Content |
|---|---|
| `offline.json` | The index: collections (kind, id, name, song ids, playlist `changed` time, empty after an own edit until the next sync) and songs (the server's suffix, size and duration, cover id, `done`, and the quality, format and size of the file on the phone) |
| `songs/<sha256 of the song id>.<suffix>` | The file, complete (written as `*.part` and renamed by the engine); a conversion is named from the id, the quality and the original's size, with `.opus` or `.mp3` |
| `collections/<hash>.json` | The page data of a collection (the album with `song`, the playlist with `entry`, Liked Songs as `song`/`album`/`artist`), including the songs' ReplayGain fields, for #56 |
| `covers/<hash>.png` | The cover once per cover id, 400 px |
| `lyrics/<hash>.json` | `getLyricsBySongId`'s `structuredLyrics`; an empty file where the server has none |
| `queue.json` | The engine's saved queue |

Song files in the app's own directory are named from a hash, never from
server data. The files carry their own tags, so ReplayGain works as when
streaming ([playback](playback.md)). For a [download
folder](#download-folder-117) the names are readable.

# Download folder (#117)

**Preferences → Offline → Download Folder** (`offline_folder_ui.py`,
toolkit `FolderRow`): *In the App* (default, everything above) or a
folder from the file chooser, e.g. on the microSD card
(`Account.download_folder`, the path as the portal gave it). It applies
to downloads and Smart Downloads alike[^nauta-117].

- **Names**: `<Album Artist>/<Album>/<disc>-<track> <Title>.<ext>`
  (`offline_names.py`; the disc only when a song of the album says there
  is more than one, else `<track> <Title>`; the album artist is
  `displayAlbumArtist`, else `albumArtists[0]`, else `artist`; `.opus` or
  `.mp3` for a converted quality). Every part goes through the toolkit's
  `safe_name()` (no `/`, none of `<>:"\|?*`, at most 240 bytes). A name that
  is taken, by another song or by a file of the user's, gets ` (2)`,
  `(3)` (`unique_name`, case-insensitive for FAT); a file of the user's
  is never replaced.
- **Index** (stays in the app's directory with `queue.json`, covers,
  lyrics and the collection snapshots): an entry has `meta` (what names
  the file), and for a song in the folder `dir` (the folder) and `path`
  (below it). Entries without them, the whole index of before, are
  unchanged (the hashed path below `songs/`): no migration step is
  needed. `Store.place()` decides the path when a song is queued and keeps
  it (`offline_places.py`); a target is below the offline root, or
  absolute for a song in the folder, so `root / target` is always the
  file. The engine gets the path below its own root (`Store.job_target`).
- **Engine**: `Downloader(folder, …, state_dir=app dir, external=True,
  used=…)`. The space limit counts the app's directory plus Nauta's own
  files and unfinished parts in the folder, never the user's other files.
  A song's file counts from the moment it has its name (#218), while its
  job still runs and before the index says `done`: the engine (toolkit
  v0.27.0) reserves no room for it from then on, so a file missing in the
  count would let the next song past the limit (tests at the exact limit
  in `tests/test_offline_folder.py`). `Folder._published()` tells a song
  from a file of the user's at its name by the job's `published` flag,
  which the engine saves right before the file gets its name, or, when
  the job has left the queue, by this engine having begun it;
  the 500 MB reserve is the folder's disk (`offline_folder.py`).
- **Removing** (a collection, Remove All, Smart Downloads making room,
  a replaced song) deletes only files in the index that the app has
  finished writing (`offline_entries.written`; a queued song already
  has its name, and a file there may be the user's: of an unfinished
  song only the engine's hidden part goes) and then the artist
  and album folders if they became empty (`offline_jobs.remove`, at
  most two levels, `rmdir` refuses a folder with anything else in it).
  Nothing else in the folder is touched, the folder itself never.
- **Changing the folder** (`Offline.apply_folder`): a new engine for the
  new folder, unfinished songs are placed there (their parts in the old
  place are removed), finished songs stay and play where they are. A toast
  offers **Move Downloads** (`offline_move.py`, a worker thread with a
  progress dialog and Stop): per song the toolkit's
  `download_publish.copy_new(…, root=folder)` writes the copy as a
  hidden `.<name>.part`, gives it its name without replacing a file and
  syncs file and directory (toolkit
  [Move Downloads](../../phosh-toolkit/docs/downloads.md#a-folder-outside-the-app)).
  If the name is taken, also by a file that appears during the copy, the
  song takes the next free name, `(2)`, in the user's folder and is
  copied again; below the app's own directory it stays where it is
  (#123). Stop, and closing the account, end the copy within a song (it
  is asked before every 1 MiB, #144): the part and the folders made for
  it are removed, and that song counts as not moved, not as failed. A
  folder that goes away meanwhile is not made again. One move runs at a
  time: a second one waits for the song a stopped one still finishes, as
  two copies to one name would remove each other's files. Only after the copy
  is the index changed on the main loop, and only then the old file
  deleted, so a stop, a lost card or a crash leaves every song at the
  old or the new place. Moving back to *In the App*
  works the same.
- **Folder gone** (card out, grant revoked): `Offline.check_folders()`
  (at start, every 10 s, on a job's failure) marks the folders that are
  not there (`Store.unavailable`): their songs count as not downloaded
  (`is_done`, `counts`, `path`), collections show the failing state, a
  banner on the main page says "The download folder is not available ·
  Downloads wait" with **Try Again**, and the engine is blocked
  (toolkit kind `folder`; the folder is never created on a card that is
  out). When the folder is back the waiting downloads go on by
  themselves.
- **Closed or killed as a song finishes** (#220, `offline_finished.py`):
  the engine takes a finished job out of `queue.json` before the main loop
  puts the song in the index, and a restart in between knew neither, so it
  downloaded the song again as `… (2)`. `FolderQueue.remove()` now writes
  the job, its folder and the file's length to `finished.json` *before*
  the job leaves the queue file; `Offline._on_job` drops it once the index
  has the song. What is still in it at the next start (or when the folder
  changes) goes into the index without a request, if a regular file of
  that length is at the name; with the folder away the record is believed,
  as the index is for every other song there. A file without a record is
  the user's, whatever its size; one the user put in the place of the
  recorded file is taken for the song only if it has exactly its length. A
  recorded file nobody wants any more is deleted. The index is also saved
  when songs get their place, so that a job killed between its file's name
  and the end of the job (the engine's `published`) is the same job after
  the restart. It relies on the engine ending a finished job with
  `Queue.remove()`; `tests/test_offline_finished.py` fails if a toolkit
  release changes that.
- Files carry their tags as the server sent them; no retagging.
- A name is chosen when the song is queued (never one that is taken). If
  the user's file appears at it before the download ends, the toolkit
  refuses to replace it (job `failed`, `error == "exists"`, toolkit
  v0.13.1) and `Offline.renamed_for_exists` gives the song the next free
  name and queues it again. `resume(id)` would keep the finished part
  until the name is free, but the user's file may stay, so Nauta
  downloads again (`cancel` + `add`) instead of waiting.
- Not here yet: songs of the folder showing up as local music
  (#116; the offline index will tell them apart, so a download folder
  inside a Music Folder does not show its songs twice).

# Play cache (#82)

Songs streamed recently stay on the phone (`play_cache.py`,
`play_cache_ui.py`)[^nauta-82]. The media proxy is the only place that sees
the bytes of a played song, so the window gives it a `tee` hook
(toolkit v0.11.0, [shared connection](../../phosh-toolkit/docs/shared-connection.md#play-cache-hook-mediaproxytee));
no song is fetched twice.

- **What is kept**: a whole answer of `stream` (a `200`, or a `206` from 0
  to the end, with a length) of the original file, or of any song the
  server did not convert: the index records the `maxBitRate` that was
  asked (`bitrate`, 0 the original) as the mark of a lower quality. A song
  the server converts live has no length and is never kept. A seek, a
  stop or a changed route aborts the sink and leaves nothing. Not kept: a
  downloaded song, a song already cached in this quality or better, a
  song bigger than the limit, anything when the disk has less than the
  500 MB reserve to spare, and nothing at all in Offline Mode (the proxy
  refuses).
- **How**: the sink runs on the proxy's request thread, never the main
  loop: `write()` goes straight into the hidden part file
  `.<name>.<n>.part` (mode 0600; two requests for one song each get their
  own part), `finish()` renames it to `<sha256 of the song id>.<suffix>`
  (suffix from `Content-Type`) and records it. Several threads share one
  lock-guarded index. The main loop only hears `changed`.
- **Where**: `$XDG_CACHE_HOME/nauta/plays/<account>/` with `plays.json`
  (`{song id: {file, bytes, bitrate, last}}`), so the system may clear it
  like any cache; the demo keeps it next to its offline root. Parts and
  files no entry knows are swept at start.
- **Limit**: Preferences → Offline → **Play Cache** → *Size* (Off, 250
  MB, 500 MB, 1, 2, 4 GB; default 1 GB, `Account.play_cache_mb`). After each
  song and when the size is lowered, the least recently played songs go
  until the total fits (`last` is set when it is kept and when it is
  played). **Clear Cache** acts at once ("Play cache cleared"; nothing the
  user made is lost).
- **Playing**: `Offline.uri(song id, bitrate)` is the downloaded file, else
  the cached one (not one in a lower quality than the stream quality now
  asks for, unless offline: then any), so it plays from the file like a
  download, online and offline; `Offline.playable()` ungreys cached
  rows offline. A song that is downloaded afterwards leaves the cache
  (`PlayCache.forget`); the download never reads the cache.
- **Storage**: its own row and bar *Play Cache* next to Downloads and
  Smart Downloads; *Other Cache* is what is left of the cache directory
  (covers).
- **Free Up Space Automatically** (the setting of [smart
  downloads](smart-downloads.md)): a download that fails for room on the
  disk first takes cached songs, least recently played first
  (`Offline.free_cache`), then smart downloads, never the user's
  downloads. Not when the limit, not the disk, is what is missing.
- Offline, only songs that were played to the end through the proxy are
  there; the pages offline still list downloaded collections only, but a
  cached song in the queue or Next Up plays.

# Modules

| Module | Job |
|---|---|
| `offline_store` | The index: reference counts, undo, stray files. Pure |
| `offline_saving` | The index and the page snapshots on the disk: read, written, kept for the next try when a write fails ([a full disk](#a-full-disk)). A mixin of the store |
| `offline_entries` | Where an entry's file is (also in another quality), what it takes, what a removal or a change of quality keeps for undo. Pure |
| `offline_requality` | The index's sizes (what a collection frees) and Download Again with undo. Pure; a mixin of the store |
| `offline_quality` | The quality presets and the space limits. Pure |
| `play_cache` | The play cache: index, the proxy's sink, limit and eviction. No GTK |
| `play_cache_ui` | Preferences → Offline → Play Cache |
| `offline_names` | The readable path of a song in the download folder. Pure |
| `offline_places` | Where a song is (app directory or user's folder), naming, moving. A mixin of the store |
| `offline_folder` | The engine for the folder, is the folder there, `apply_folder`. A mixin of `Offline` |
| `offline_finished` | The record of songs that finished but are not in the index yet, and what the next start does with it. A mixin of `Offline` |
| `offline_move` | Move Downloads. A mixin of `Offline` |
| `offline_folder_ui` | Preferences → Offline → Download Folder and the move dialog |
| `offline_extras` | Cover and lyrics saved with each finished song, one song at a time |
| `offline_sync` | What the server says a collection holds now (`Fresh`, `fetch`). Blocking |
| `offline_updates` | `Updates`: one sync at a time, collection after collection; a sync asked for meanwhile follows with its kinds |
| `offline_fetch` | The request for one song file, handed to the engine: `download`, else `stream` |
| `offline` | `Offline`: joins engine, index, connection, network and timer; signals `changed`, `problem` |
| `offline_button` | The Download button, the song row mark and the greyed rows while offline |
| `quiet` | Offline Mode for a router: no request at all |
| `stored` | The library as the phone holds it (the calls of `api.Subsonic`) |
| `reader` | Where a page reads: server or phone |
| `offline_jobs` | A mixin of `Offline`: the engine's jobs for the songs the index wants, the conversion's format, files to delete |
| `offline_manage` | A mixin of `Offline`: quality, space limit, storage figures, Download Again, Remove All, pause and retry |
| `offline_button` | The Download button, the line that says how much room is missing, and the song row mark |
| `offline_preferences` | Preferences → Offline and its Undo toasts |
| `offline_list` | The list of downloaded music (reached from the storage row) |

The engine is `phosh_toolkit`'s `Downloader`
([downloads](../../phosh-toolkit/docs/downloads.md)): two songs at a
time, saved queue, resume with `Range`, retry with backoff, room check.
Songs are queued with one `add_many()`, which writes the queue file once
(`add()` writes all of it for every song: a playlist of 2000 songs held
the window for half a minute, #175). It queues nothing when one target is
refused, so `offline_jobs` then leaves out that song (a symbolic link in
the user's folder that leads out of it) and queues the others.
Songs leave the queue with one `cancel_many()` for the same reason
(removing a playlist of 1000 queued songs held the window for about 11 s,
#198); replaced songs leave before their new jobs are added, as the queue
takes no id twice.
Pause, resume and retry change them with one `pause_many()` or
`resume_many()` (about 10 s for 1000 songs before, #216).
In a converted quality the index is saved once as well, after the format
and place of every song are set and before the jobs are queued
(`Store.plan()` does not save; #199).
It never sees an address or credentials: `offline_fetch.Source.open`
makes the request through the account's connection and passes the engine's
`cancellable` on to `Client.open()`, so stop, pause, cancel and network off
also end a request that still waits for its headers.
Every hand-off from a worker thread to the main loop (the engine's
`notify`, the burst of `changed`, the streaming `problem`, the format
probe, a call refused in Offline Mode) uses
`GLib.idle_add(…, priority=GLib.PRIORITY_DEFAULT)`: at the default idle
priority it never runs while slow frames keep the window redrawing (a
spinner on a busy phone), #98.

# Download settings (#55)

Preferences → **Offline** (`offline_preferences.py`)[^nauta-55]:

- **Download Quality**, separate from the streaming qualities: *Original*
  (the default), *Very High* (Opus 256 kbit/s, about 115 MB per hour),
  *High* (Opus 160, about 72 MB) and *Normal* (Opus 96, about 43 MB); the
  subtitle names the size per hour. The server converts
  (`download?format=opus&bitrate=…`). Where it has no Opus transcoding
  (the first conversion is a request that only reads the answer's
  `Content-Type`, `ogg` or `opus` or not), the same bitrate is asked as
  `mp3`. A conversion is saved as `songs/<hash of id, quality and the
  original's size>.opus` (or `.mp3`): another quality is another file, and
  a song the server replaced is not mistaken for a complete file (the
  server announces no length for a conversion, so the engine's `Job.size`
  is none, `resumable` is false and `estimate` is bitrate × duration).
- A new quality applies to songs that are not downloaded yet. For the
  finished ones a toast offers **Download Again**, which then says
  "Downloading again" with Undo: the old files stay and play until each
  new file is complete *and* the toast is gone (`Store.requalify`,
  `Store.revert`, `Store.release_old`; the index keeps the old file's facts
  in the entry's `old`). A restart ends the undo and removes the old files.
- **Download Using Mobile Data** (off) and **Only at Home** are two
  switches that set `Account.download_on` (`wifi`, `any`, `home`); *Only
  at Home* wins and greys the other out. Mobile data means a metered
  network ([Network](#network)).
- **Space Limit**: no limit, 1, 2, 4, 8 or 16 GB (decimal, like the disk's
  own figures), `Account.download_limit`; the engine's `limit` counts
  everything the account's downloads keep (covers and lyrics too) and
  never leaves less than 500 MB of the disk free. A collection that would
  pass the limit is downloaded as far as it fits; the rest fails with
  kind `space`, shown as "Waiting for space, 120 MB missing" on the
  button, the collection's page and the list. Raising the limit, removing
  a collection or tapping Try Again queues them again (`retry_space`). A
  song that was downloading at that moment may have measured the room
  before it grew (the engine measures once per start, on its worker
  thread); if it then fails for space, it is queued once more
  (`retry_measured_early`, #91) instead of waiting until the next
  change.
- **Storage**: downloads, [smart downloads](smart-downloads.md), cache
  and free space with a bar each (their share of the disk). The
  Downloads row opens the list.
- **Remove All Downloads** (not the smart downloads, which have their
  own switch): acts at once with an Undo toast ("Removed all
  downloads"); the files go when the toast is gone, also when the dialog
  closes.
- **Downloaded Music** (`offline_list.py`): *In Progress* (downloading,
  waiting for a network, paused, waiting for space or failing with the
  reason, a progress bar, pause or resume, retry) and *Downloaded* with
  the size removing the collection would free (songs another
  collection holds do not count), sorted by size or by name, and a
  button that removes a collection with an Undo toast. Pause, resume and
  retry act on the songs of one collection; a sync or a network that comes
  back retries failed songs but leaves paused ones paused
  (`retry_unpaused`, which clears the engine's `blocked` even when every
  song is paused).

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
  and with an estimated length) are the quality presets
  ([settings](#download-settings-55)); the engine's `Job.resumable=False`
  and `estimate` are for them. Where `download` is off, the same
  conversion comes from `stream?format=…&maxBitRate=…`.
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
  server sends no `changed`). Editing a playlist in Nauta syncs the playlists at once;
  the page data has the edit before that ([outbox](outbox.md#playlist-edits-and-the-conflict-rule)).
- **Albums**: `getAlbum`; songs added, or replaced on the server (a new
  size or suffix), follow.
- **Liked Songs**: `getStarred2`; liking or unliking a song in Nauta
  syncs Liked Songs (only) at once.
- When: at start, when downloads become allowed, after editing a
  playlist or a like, after Undo of a removal (playlists or Liked
  Songs: no sync read them meanwhile), and every 6 hours while the app
  runs (it runs in the background while music plays).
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

# A full disk

`Store.save()` never raises (#258, `offline_saving.py`): what is in memory
counts, `Store.unsaved` says why the disk does not have it, and the next
save writes everything that is missing, page snapshots before the index.
A file is replaced whole or stays as it was.

- **A sync** goes on to the next collection and ends. Before, the error
  left `Updates.running` set, and no sync ran until a restart.
- **Removing** works at once: when Undo is over the files are deleted, and
  then the index is saved in the room they leave.
- **Tried again** after files were deleted, every 10 s (`_on_check`) and
  when the downloads close. The first check that still fails says
  "Downloads not saved: No space left on device", once per full disk.
- **Files left behind** (`Store.take_stale()`: the old quality, a replaced
  song) stay until the index is saved, by the retry or with any other
  change: the one on the disk still names them. One that is in use again
  by then, or belongs to a removal that can be undone, is not deleted.
  The records of songs that finished in the user's folder
  (`finished.json`) wait and go in the same way.
- **After closing** (a toast with Undo outlives its account) a manager no
  longer tries again: the index is the next manager's.
- **Move Downloads** is the exception that does need the index on the disk:
  `commit_move()` raises, the copy goes, the song stays at its old place
  and the move ends, saying how many songs could not be moved. Before, the
  copy was deleted and the old file after it.

Closed while the disk is still full, the app starts with the index of
before: a removed collection is listed again, without the files that were
deleted, e.g. when they were on a card and the full disk is the app's.
Removing it again is enough.

# Network

`download_network.allowed(policy, available, metered, route)`:
`Offline.update_network()` runs it whenever the route changes, the
network watcher or the metered flag changes, and tells the engine
(`set_allowed`). The network monitor is asked only for the `wifi`
policy: in the Flatpak its first use goes through the network portal,
which kept the demo (policy `any`, screenshots in CI) from showing a
window where no portal answers. When the monitor says "not metered",
`download_network.metered()` (toolkit v0.10.0) also asks NetworkManager's
devices: on the Fairphone 6 NetworkManager has no primary connection and
the monitor called mobile data free (#74). Not allowed: running downloads stop at the next chunk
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
  the outbox, which keeps plays and likes ([outbox](outbox.md)). The
  MusicBrainz client of the [discography](discography.md) has its own
  `quiet` flag, set by the window: its calls and the Cover Art Archive's
  covers raise the same error, and a refused cover is asked for again
  later. The release page's Download searches YouTube Music through
  `Downloads.search`, so it is refused too. Ending Offline Mode resolves
  the route again and the outbox is sent.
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
  playlist brought: its songs on the phone), the artists of those albums
  (a guest artist of a song is not listed but its page opens, with the
  albums that hold its songs), playlists as downloaded, Liked Songs (the
  liked ids when known, else as downloaded with the likes and unlikes made
  here since, `Favourites.current`), search over title, artist
  and album (every word must occur), lyrics and covers saved with the
  songs. Lyrics that are not on the phone are an error with Try Again,
  not "No Lyrics". The index is built in a worker from a copy of the
  collections and not kept when the downloads changed meanwhile. Albums are listed by
  name: the server's orders need its play counts, so the sort button is
  hidden. A downloaded album or playlist page shows its songs as
  downloaded, the ones not on the phone yet greyed out; an album page also
  the files of the album in the [music folders](local-music.md#what-is-done) that
  the download lacks.
- **Downloaded toggle**: a button in the header of the main page (one
  state for Albums, Artists and Playlists), of search and of Liked Songs
  (`offline_button.filter_toggle`). Its icon is `drive-harddisk-symbolic`,
  not the Download action's arrow (#128); tooltip and accessible label
  are "Show Downloaded Only" in every state. Offline it is on and cannot
  be turned off; the offline banner says why. While a route is searched
  for ("Connecting…") the pages and the toggle stay with the source they
  show; an answer to an earlier load or search never replaces a later
  one (also when it comes from the other source).
- **Greyed out**: while offline a song row that is not downloaded gets
  `dimmed`, the tooltip "Not downloaded" and cannot be activated
  (`offline_button.availability`). The player skips such songs for next,
  previous, the end of a song, Play and Shuffle; the restored queue starts
  at the first downloaded song; a play with none downloaded says so
  ("None of these songs is downloaded").
- **Not available offline**: Find New Music (the menu item and the
  button of an empty search are off), Song Radio and Album Radio
  (menu items off), the artist page's Artist Radio, Popular and Fans Also
  Like (rows with the tooltip "Not available offline"). A GTK menu item
  has no tooltip: it is only greyed. The Download button says "Go online to
  download" for something that is not downloaded.
- **Covers** come from the cover saved with each song (400 px), also for
  other sizes; a cover that is not saved stays the placeholder. They are
  cached under their own key (`-phone`), so the server's sizes replace
  them once online.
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

- `tests/test_offline_full_disk.py`: a sync, removing, Remove All with Undo,
  Download Again, closing, a closed manager's toast, the records of
  finished songs and Move Downloads while writes below the downloads
  directory fail half way.
- `tests/test_offline_finished.py`: closed or killed as a song finishes
  (the files as they are at every write of the queue file, copied and
  started again; no real kill, no power cut), the user's file at the name,
  the card out, a folder change, a broken record.
- `tests/test_offline_folder.py`: names, collisions, the index of an
  older version, an album and Smart Downloads in a folder, removal that
  keeps the user's files, a missing folder and its return, a download that
  waits for the folder, the space count around the moment a song gets its
  name, changing the folder, Move Downloads both ways,
  stopped between and inside songs, started again at once, with a folder that goes away and a
  directory that cannot be synced (fakes, no real card); `tests/test_offline_settings_ui.py`: the row, the toast, the
  banner.
- `tests/test_play_cache.py`: the cache on its own (sink, aborted stream,
  limit, least recently played, qualities, two streams of one song, not
  kept with a download) and through the real proxy, connection and demo
  server (replay from the file, off, limit, a download takes the song
  over, a full disk takes the cache first).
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
  queue offline; `tests/test_discography.py` and
  `tests/test_discography_ui.py`: nothing goes to MusicBrainz, the Cover
  Art Archive or YouTube Music in Offline Mode.
- `tests/test_offline_settings.py`: converted files (Opus, the MP3
  fallback, `stream`), Download Again with Undo and after a restart,
  songs waiting for space and following a higher limit or a removal
  (also a song that measured the room just before the removal, and
  one that then still does not fit and gets only one more try),
  what removing a collection frees, storage figures, Remove All with
  Undo, pause and retry, and the index functions.
- `tests/test_offline_settings_ui.py`: the switches, the quality and the
  limit being saved, the toasts, the list (sorting, removing, progress)
  and the note on an album that does not fit.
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
- Converted downloads against a real Navidrome ([owner
  checks](owner-checks.md#download-settings-55)): the `Content-Type` of an
  Opus conversion (`audio/ogg` in the source,
  [Subsonic API](subsonic-api.md); the probe reads `ogg` or `opus`). The
  probe asks for one song: where the server has no Opus and that song's
  original is itself Ogg, the probe reads `ogg` and the songs are saved
  as `.opus` though the server sends their originals. Whether a converted file
  carries the tags (ReplayGain falls back to the stored
  `replayGain` of the song's metadata if not), and that a conversion
  cut short by a broken connection is not kept as a complete file (a
  body without a length: toolkit [downloads](../../phosh-toolkit/docs/downloads.md)
  lists it as not verified). The demo imitates the answers.

[^nauta-82]: https://github.com/nexumia-de/nauta/issues/82

[^nauta-117]: https://github.com/nexumia-de/nauta/issues/117

[^nauta-53]: https://github.com/nexumia-de/nauta/issues/53#issuecomment-7279157929
[^nauta-54]: https://github.com/nexumia-de/nauta/issues/54
[^nauta-55]: https://github.com/nexumia-de/nauta/issues/55
[^nd-stream]: Navidrome server/subsonic/stream.go
[^nd-media-streamer]: Navidrome core/stream/media_streamer.go
