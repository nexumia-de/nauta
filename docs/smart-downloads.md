---
type: Concept
title: Smart downloads
description: Music played recently and often kept on the phone by itself - the switch and Songs to Keep, which songs are chosen (play history on the phone, the server's play counts, Liked Songs), when the choice is made, the automatic playlist, and how smart downloads make room for the user's own downloads.
tags: [offline, downloads, smart-downloads, play-history, storage]
resource: ../nauta/smart.py
generated: { by: claude-code/2.1.332, at: 2026-12-07T12:00:00Z }
sources:
  - id: nauta-58
    resource: https://github.com/nexumia-de/nauta/issues/58
    title: Nauta, smart downloads (recently and often played music kept on the phone)
  - id: nauta-53
    resource: https://github.com/nexumia-de/nauta/issues/53#issuecomment-7279157929
    title: Nauta, offline mode decisions of 2026-11-30 (smart downloads off by default)
  - id: nd-responses
    resource: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/responses/responses.go
    title: Navidrome server/subsonic/responses/responses.go (Child.playCount, played), main at c18b046
  - id: nd-album-lists
    resource: https://github.com/navidrome/navidrome/blob/c18b046/server/subsonic/album_lists.go
    title: Navidrome server/subsonic/album_lists.go (getAlbumList2 frequent, recent), main at c18b046
---

# What it is

Like YouTube Music's smart downloads[^nauta-58]: with **Preferences →
Offline → Smart Downloads** on, the app keeps the songs the user plays
recently and often on the phone, without being asked per album. Off by
default (owner's decision, delegated, 2026-11-30)[^nauta-53].

- **Songs to Keep**: 50, 100, 200 (default) or 500.
- **Free Up Space Automatically** (on): when a download the user asked
  for does not fit the space limit or the 500 MB reserve, smart
  downloads are removed to make room, the least recently played first.
  Music the user downloaded is never removed.
- **Storage**: a bar of its own, *Smart Downloads*, next to *Downloads*
  (which no longer counts them).
- **Library → Playlists**: an automatic playlist *Smart Downloads*
  (subtitle "Automatic · 200 songs", clock icon) while the switch is
  on. Its page plays, shuffles and queues the songs like a playlist and
  says that the app chooses them; it has no edit, Download or delete.

Smart downloads use the download quality and the networks of the other
downloads ([offline listening](offline.md#download-settings-55)). They
are not part of *Remove All Downloads* nor of the list of downloaded
music: switching them off removes them at once (no Undo: switching on
brings them back).

# Which songs

`smart_select.select()` is one pure function (tests:
`tests/test_smart_select.py`). Subsonic has no "most played songs"
call, so it fills the list in this order:

1. **Plays on this phone** (`play_history.History`): every song the
   player counts as played (half of it or four minutes, the scrobble
   rule of [playback](playback.md)), with the time of each play, kept for
   90 days in `history.json` next to the account's downloads. A play
   weighs 1 now and half as much every 14 days (`HALF_LIFE_DAYS`), so
   four plays two months ago weigh less than one today.
2. **Played on the server** (also by other clients): the songs with a
   `playCount` above 0 of the albums `getAlbumList2` lists as `frequent`
   and `recent` (20 each), most played first. Navidrome sends
   `playCount` and `played` on every song (`Child`)[^nd-responses]; the
   list types are in `album_lists.go`[^nd-album-lists].
3. **Liked Songs** (`getStarred2`), in the server's order.

A song a downloaded album, playlist or Liked Songs holds is covered: it
is not chosen and does not count towards Songs to Keep. Videos are left
out.

# When

`smart.Smart.refresh()` chooses again:

- at start (from the history and the last answers, before the route is
  known), when the route is found, and when downloads become allowed
  (a network that is not metered, or home, as set);
- every 12 hours while the app runs;
- when the switch or Songs to Keep changes.

The server is asked (the album lists, up to 40 `getAlbum`, and
`getStarred2`) at most once a day (`FULL_EVERY`) and only on a network
downloads may use; switching on asks at once. The answers are kept in
`smart.json`, so a refresh in between, or the next start, only reads
the history. A song that leaves the choice and no other collection holds
is deleted at once.

# Where it is

Smart downloads are one more collection of the offline index, kind
`smart`, id `smart` (`offline_store.SMART`): files, reference counts,
quality and the engine are those of the other downloads, and a song
smart downloads share with an album is stored once. The collection's
page data (`collections/<hash>.json`) holds the chosen songs, best
first: the automatic playlist reads it, also offline. Collection syncs
(`offline_updates`) leave it alone.

| File below the account's offline directory | Content |
|---|---|
| `history.json` | `{"songs": {id: {"song": fields of the song, "plays": [ms]}}}`, 90 days |
| `smart.json` | The last answers of the server: `fetched` (ms), `server` (played songs), `liked` |

# Making room

`Smart.make_room(job)` runs when a download fails for lack of room
(the engine's kind `space`). The engine's notice reaches the main loop
later (`GLib.idle_add`), so `Offline.failed_for_space` first reads the
song's current job: a song queued again meanwhile (a removal, a higher
limit, room made for another song) or gone from the queue frees nothing;
if its new run fails, it sends a new notice. `make_room` gets the current
job, with what is missing now (#96).

- A smart download that does not fit is left out of the choice, so the
  smart downloads keep what fits instead of waiting for space. The next
  refresh tries again.
- A song the user downloaded: with *Free Up Space Automatically* on,
  smart downloads give way in the order of `smart_select.least_wanted`:
  those not on the phone yet, then the least recently played on this
  phone (never played here first), the lower ranked among equal ones,
  until the room the engine says is missing (`Job.missing`) is free.
  If removing all of them would not be enough, none is removed. Then
  the songs that waited for space are queued again.

# Modules

| Module | Job |
|---|---|
| `play_history` | The plays on this phone, 90 days. Pure |
| `smart_select` | Which songs, and which give way first. Pure |
| `smart` | `Smart`: refresh, the server's answers, the collection, making room |
| `smart_page` | The automatic playlist's page |
| `smart_preferences` | The switch, Songs to Keep and Free Up Space Automatically |

The demo server gives the songs of played albums a `playCount`; the app
action `app.smart-downloads` switches smart downloads on and opens the
page (`release.toml` shot `smart-downloads`).

# Not here

The play cache (songs streamed recently kept, with their own bar and
Clear Cache) needs a tee in the toolkit's media proxy and a toolkit
tag: nexumia-de/nauta#82, nexumia-de/phosh-toolkit#93.

# Not verified

- Against a real Navidrome: `playCount` on `getAlbum`'s songs (read from
  the source; the demo imitates it).
- On the phone: a week of normal use, then flight mode — how much of
  what the owner wants to hear is there ([owner
  checks](owner-checks.md#smart-downloads-58)).

[^nauta-58]: https://github.com/nexumia-de/nauta/issues/58
[^nauta-53]: https://github.com/nexumia-de/nauta/issues/53#issuecomment-7279157929
[^nd-responses]: Navidrome server/subsonic/responses/responses.go
[^nd-album-lists]: Navidrome server/subsonic/album_lists.go
