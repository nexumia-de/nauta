---
type: Concept
title: Plays, likes and playlist edits made offline
description: What the outbox keeps while the server cannot be reached - plays with their time, likes (last action wins), playlist edits with the conflict rule, new playlists - where the file is, how it is sent, and what happens when the server says no.
tags: [offline, outbox, scrobble, likes, playlists, navidrome]
resource: ../nauta/outbox.py
generated: { by: claude-code/2.1.332, at: 2026-12-03T04:00:00Z }
sources:
  - id: nauta-57
    resource: https://github.com/nexumia-de/nauta/issues/57
    title: Nauta, send plays, likes and playlist edits made offline to the server
  - id: nd-annotation
    resource: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/media_annotation.go
    title: Navidrome server/subsonic/media_annotation.go (Scrobble), main at c18b046 (2026-12-02)
---

# What it does

Spotify counts offline plays and keeps offline likes; so does Nauta. When
the route is *Offline* (or a request fails because the server cannot be
reached), these are kept in a file and sent when the route is back
([connection](connection.md)):

| What | Kept as | Sent as |
|---|---|---|
| A song that counted as played (half of it or four minutes, [playback](playback.md#scrobbling)) | the song and the time it counted, in ms | `scrobble` with `submission=true`, `id` and `time` repeated, up to 50 plays per request |
| A like or unlike of a song, album or artist | the item and the last action | `star` / `unstar`; an earlier action on the same item that was not sent yet is dropped |
| An edit of an own playlist: add, remove, put back (Undo of a removal), new order, rename | the edit, with the playlist's `changed` time the user saw (none for put back) | `updatePlaylist` (add, remove by index, rename) or `createPlaylist` with `playlistId` (new order; put back: the server's songs read just before, in that order or with the song at its index) |
| A new playlist | its name and songs | `createPlaylist` |

Waiting likes and unlikes show in the app like sent ones, also after a
restart without the server (`Outbox.waiting_stars`,
[likes](library.md#likes-favouritespy), #166).

"Now playing" (`submission=false`) is never kept: it is not sent while
the route is *Offline* and not sent later. Plays made while connected go
through the same file and leave it at once. The play queue is kept on
the phone only (`queue.json`); the app never sent it with
`savePlayQueue`, so there is nothing to send.

# Where things are

`$XDG_DATA_HOME/nauta/offline/<account>/outbox.json`, next to the
account's downloads ([offline](offline.md#where-things-are)): a file per
account, so plays of one user or server never go to another. (The issue
named `offline/outbox.json`.) Entries are kept in the order they
happened, each with a number that only grows. The file is written after
every change and replaced as a whole. A file that cannot be read is kept
as `outbox.bad` and the outbox starts empty. A file that cannot be
written (disk full) leaves the entries in memory: they are still sent,
but lost when the app quits. The demo (`NAUTA_DEMO`) keeps its outbox in
its own temporary folder, like its downloads.

# Sending (`outbox_sender`)

- It runs when the route changes to local or remote, at start, after
  every new entry while connected, and after a failed send (see below).
  One step at a time, in order: plays that follow each other go
  together (up to 50), every other entry on its own.
- An entry leaves the file only after a successful answer. A failure
  to reach the server, an HTTP error or a sign-in problem keeps it;
  the next try is after 30 s, then 1, 2, 4 … up to 15 minutes. A
  failed send for a sign-in problem waits for the next route change.
  An answer that is not from a Subsonic server (a Wi-Fi login page or a
  proxy answering with HTML) counts as an HTTP error: kept.
- A Subsonic error answer (HTTP 200 with `status: failed`) means the
  server will never take the entry: it is dropped. For a batch of plays
  the plays are first sent one by one, so one song the server does not
  know does not lose the others; once it is dropped, the rest go in
  batches of 50 again. A like it refuses is undone in the app
  with a toast; a refused playlist edit or new playlist is reported
  with a toast. (Navidrome itself answers a `scrobble` with `ok` and
  only logs an unknown song[^nd-annotation].)
- `time` is when the song counted as played, not when it started.
  Navidrome refuses a different number of `id` and `time` values, so
  every play carries its own time[^nd-annotation]. A reply lost on the
  way means the batch is sent again and counted twice; Navidrome has no
  way to tell.

# Playlist edits and the conflict rule

- An edit shows on the open page at once, connected or not (#193): the
  page shows the playlist as the server has it, as far as known
  (`PlaylistPage.server_playlist`), plus the edits it lacks
  (`Sender.edited`: the direct one on its way, then those in the outbox).
  An edit the server took moves from the second to the first
  ("playlist-saved"), so it neither goes missing nor counts twice until the
  page has read the new version. A refused one is dropped, which brings the
  server's version back. "playlist-edited" makes the open pages look again,
  before the next frame and once for several edits; the page is only filled
  again when its songs or name differ, and during a drag when that ends.
- Edits of one playlist join one entry, with the
  `changed` time of the playlist the user saw when the first edit was
  made.
- Before the first edit of an entry is sent the server's playlist is
  read. If its `changed` is **later** than the stored one, the server's
  version wins: the entry is dropped and the toast says "Playlist
  changed on the server; your offline edits to “Name” were not
  applied". Edits of the playlist that wait in a later entry go as well:
  they were made on top of the dropped ones. Without a `changed` on one
  side (or one with a time zone and one without, which can't be
  compared), any difference counts as later.
- A kept removal is checked against the server's list just before it is
  sent (`removal()`; the list is read once per entry, with the conflict
  check, kept up to date with every edit sent, and read again after an
  `order`): the server removes by index only, so the removal
  goes to its song's index there and is skipped when the song is gone,
  instead of taking out whatever song now has the old index.
- Removing and putting back several songs are one edit each
  (`remove-songs`, `insert-songs`, with a list of indexes and songs, #161).
  `removals()` finds each song like `removal()`, no place twice, for a
  song the playlist has more than once. The page removes a single song this
  way too; `remove` is still read from files of earlier versions, and
  `insert` is used by the hand-over of local songs. These removals are
  checked against the server's list also when sent directly.
- A moved row is kept as `reorder` with the ids in the page's order, which
  says only how songs follow each other, not which there are (#186): the
  page may still show the list from before an edit on its way. In
  `reordered()` a song taken out of the server's list since does not come
  back and one added since keeps its place there; when nothing changes,
  nothing is saved. `order` replaces the whole list: it sends what a
  playlist of the phone became while it was being made on the server
  (songs added too), and is what earlier versions kept for a moved row.
- Edits already sent are removed from the entry at once, so a retry does
  not send them twice and does not take its own earlier edits for a
  conflict.
- While an entry of a playlist waits, new edits of it wait too, so
  order is kept even when the route is back. The app's requests run in
  parallel, so while a direct edit of a playlist (or a direct like of an
  item) is on its way, later ones of it are kept as well, and the outbox
  sends nothing of that playlist or item until the answer is there. An
  edit kept behind our own direct one is not checked for a conflict (the
  server's `changed` is then from our own edit). A direct edit that
  could not reach the server goes before the kept ones, and the entry is
  checked against the `changed` the user saw for it; a direct like or
  unlike that got lost is dropped when a later one of the same item
  waits.
- Whenever playlists were edited, here or by the outbox (sent, dropped
  by the conflict rule or refused), every open playlist page loads the
  playlist again. It then shows the server's version and keeps its new
  `changed` as the base of the next offline edit; with an old base, the
  server's `changed` from our own sent edits would count as a conflict.
- When the server takes an edit, every `changed` held here is from before
  it, so it is forgotten until the playlist is read again (#205):
  `PlaylistPage.edits_saved` for the open pages (also a version held back by
  a drag), `Store.edit_playlist` for a downloaded playlist, also across a
  restart; a sync's answer that may be from before the edit is not taken
  (`Updates.outdate`). An edit made offline before that read has no base
  and is sent without a conflict check. If another device changed the
  playlist in that gap, both edits stay instead of the server's version
  winning (of two renames the later sent). A page that could not read the
  playlist after the edit does so when the server is there again
  (`PlaylistPage.reconnected`), so the gap ends there.
- A downloaded playlist gets an edit as soon as the server has it (#208):
  `Offline.playlist_edited` applies it to the page data and the name, so
  the playlist opened without a connection shows it. The songs to download
  or delete follow with the next sync, which every edit starts, a moved row
  too. So that no edit is applied twice, a sync takes no version of a
  playlist that arrives while an edit of it is on its way and reads it
  again afterwards, and Download on the page keeps the server's version,
  without the edits it lacks. A playlist just taken off the phone gets
  the edits too while its toast offers Undo (#209), and Undo starts a sync.
- A playlist page reads no version while an edit of its playlist is on its
  way, direct or from the outbox (`Sender.when_settled`, #167): the answer
  could be from before or after the edit, so the page would lack a song
  handed over from the phone or apply an edit twice. An open page shows its
  songs with the edit until then, a new one its spinner; an answer that comes after an
  edit began is asked for again. Once the app is offline no page waits: it
  shows the phone's version at once, as the edit's answer may take as long
  as the request's timeout.
- Choosing a playlist for "Add to Playlist…" while the server cannot be
  reached lists the downloaded playlists (the page data saved by
  [offline](offline.md)); a playlist that was not downloaded cannot be
  chosen offline. Showing pages from the phone is #56.
- Deleting a playlist is not kept: it needs the server.

# Modules and tests

| Module | Job |
|---|---|
| `outbox` | The file and its rules (last like wins, batches, edits and their effect). Pure |
| `outbox_sender` | Sending, retry, and the calls the app makes (`play`, `star`, `edit_playlist`, `create_playlist`) |

`tests/test_outbox.py`: the file and its rules, then the sender against
the demo server with the route switched off and on: 120 plays in three
requests with their times, retry after a failure, one refused play among
good ones, likes, a lost server, playlist edits in order, the conflict,
a new playlist, a restart. `tests/test_player.py`: a played song goes
through the outbox. `tests/test_library_ui.py`: a playlist page edited
offline. `tests/test_playlist_edits_ui.py`: an open page shows direct edits
before the server answers, the server's version after a refusal, and an
offline edit right after an own one that is sent (also with a sync's old
answer, a Rename dialog or a download in between), while one made elsewhere
still wins, also after the connection was lost and came back; a downloaded
playlist opened offline has the own edits, each once, also after Undo of its
removal from the phone.

# Not verified

- Against a real Navidrome: `scrobble` with several `id` and `time`
  (read from the source, the demo imitates it), `changed` being later
  after every edit of a playlist, and the behaviour on the phone with
  Wi-Fi switched off ([owner checks](owner-checks.md)).
- The Offline Mode switch and the automatic offline route of #56: until
  then "offline" is the router's state *Offline* and a failed request.

[^nd-annotation]: Navidrome server/subsonic/media_annotation.go (Scrobble, scrobblerSubmit) at c18b046
