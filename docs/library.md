---
type: Concept
title: Library features
description: Song and album menus, selecting several songs, the swipe to queue, likes (stars) and Liked Songs, playlist editing, album orders, radio, popular songs and similar artists; what Navidrome's API allows and what it does not.
tags: [library, favourites, playlists, radio, gestures, spotify]
resource: ../nauta/actions.py
generated: { by: claude-code/2.1.317, at: 2026-11-04T20:30:00Z }
sources:
  - id: nd-pls
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/core/playlists/playlists.go
    title: Navidrome core/playlists/playlists.go (Create with a playlist id replaces the songs, Update removes by index)
  - id: nd-ann
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/media_annotation.go
    title: Navidrome server/subsonic/media_annotation.go (star, unstar)
  - id: nd-browse
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/browsing.go
    title: Navidrome server/subsonic/browsing.go (getTopSongs, getSimilarSongs2, getArtistInfo2)
  - id: nd-resp
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/responses/responses.go
    title: Navidrome server/subsonic/responses (readonly playlists, starred)
---

# Why

The owner asked for the everyday features of Spotify that Navidrome
can serve (2026-11-04): queueing from any song, a menu on every
song, likes, playlist editing, radio. Issues #27–#33; what is left
over is gapless playback (#8); crossfade, equalizer and speed (#35)
are [not planned](playback.md#not-planned), and share links (#36) are
left out by [decision](decisions/no-share-links.md).

Offline albums and playlists (#34) were not planned (closed
2026-11-22): they need their own storage, a sync that follows changed
albums and playlists, space management and an offline mode for every
page, which is the size of a milestone. The owner asked for them on
2026-11-25; they are built as the milestone M4 – Offline listening
([offline listening](offline.md), #53).

# Song menu (`actions.py`)

Every song row (album, playlist, search, Liked Songs, Popular, queue)
has a "⋮" button; a long press or a right click opens the same menu as
a `GtkPopoverMenu`, built when it opens:

- **Play Next** (inserted after the current song) and **Add to Queue**
  (at the end), each with a toast;
- **Add to Liked Songs** / **Remove from Liked Songs** (the toast
  "Removed from Likes" offers Undo, which likes it again);
- **Add to Playlist…**: a dialog of the user's editable playlists and
  "New Playlist…";
- per list: **Remove from Playlist** (own playlists) or **Remove from
  Queue** (Next Up), then **Move to Top**, **Move Up**, **Move Down**,
  **Move to Bottom** (both; for the keyboard and screen readers, see
  [reordering](#reordering-reorderpy));
- **Song Radio**, **Go to Album**, **Go to Artist**; on an album page
  without Go to Album for that album, on an artist page without Go to
  Artist for that artist (`SongActions(album_id=…, artist_id=…)`, #73);
- **Select Songs**, in lists of more than one song (not in Next Up): see
  [selection](#selection).

Album and playlist pages have the same queue and playlist entries for
all their songs in a "⋮" next to Play and Shuffle; albums also Album Radio
and Go to Artist, own playlists Rename… and Delete Playlist… (without a
question, with Undo, for a [playlist of the phone](local-music.md#phone-playlists)).

# Selection

**Select Songs** (`selection.py`, #161) in a song's menu, or in the "⋮" of
an album or playlist page, opens the songs of that list as a page with
check buttons; from a song's menu that song is selected and scrolled to. It
works in every list made by `widgets.song_list`: album, playlist, Liked
Songs, search results (those shown: five, or all after Show All), an
artist's popular songs and Smart Downloads.

It is a page of its own, not a mode of the list. Back, Escape and the swipe
back leave it like any page (toolkit adaptive rule 9), and the list below
may load again meanwhile (an outbox that sends, an upload that ends)
without touching what is selected. It holds a copy of the list, and
songs are known by their place, as a playlist may have one twice.

- A tap on a row selects it; the header shows "3 Selected" and a Select
  All / Select None toggle (Ctrl+A selects all).
- Bottom bar: Play Next, Queue, Playlist (the dialog; closing it without a
  choice keeps the selection) and More: Add to / Remove from Liked Songs
  (both when some are liked and some are not), Upload to Server for those
  only on this phone, and Remove from Playlist in an editable playlist.
  Four targets, as adaptive rule 10 asks at 360 px.
- An action leaves the selection and handles the songs in the order of the
  list. Likes go in one `star` / `unstar` (`Favourites.set_all_liked`).
  Removals from Likes or a playlist have one toast with one Undo for all.

Tests: `tests/test_selection_ui.py`, and the edits of several songs in
`tests/test_outbox.py`. Not tried on the phone.

# Swipe (`swipe.py`)

Swiping a song row **from right to left** past a third of its width
adds the song to the queue (in the queue: removes it). The row's
content follows the finger and uncovers an icon on the accent colour.
Spotify swipes the other way, but left-to-right is libadwaita's swipe
back on every page (phosh-toolkit adaptive rule 9), so Nauta keeps that
direction free. The gesture takes the drag only when it is mostly
sideways, so scrolling is unaffected. Not yet tried on the phone's
touchscreen (#28).

The row's long press sits on the same widget as the swipe
(`SwipeBox`), not on the row around it (#192). When one gesture of a
widget claims the press, GTK ends the widget's others; the gestures of
a parent only stop getting events. On the row, the long press's timer
went on during a swipe: after half a second it opened the menu, and in
Next Up the app crashed. `tests/test_swipe_pointer.py` shows it with
real pointer events (`xdotool` on Xvfb, a mouse, GTK 4.14); the other
tests feed the gestures' handlers and cannot. Not tried with a finger
or on the phone ([owner checks](owner-checks.md#drag-to-reorder-72)).

The long press also ends when the row leaves the screen ("unmap" in
`widgets.py`, #253). GTK does not do that itself: Next Up is filled
again when the song changes, and an old row that something still refers
to kept its timer. Half a second after the press its menu opened on a
row without a window, a segmentation fault in `gtk_widget_realize()`.
With the window closed while music plays (it is only hidden), the menu
opened there.

# Reordering (`reorder.py`)

Own playlists and Next Up have a drag handle
(`list-drag-handle-symbolic`, 44 × 44 px, tooltip "Drag to Move") at
the start of each row (#72). Dragging by it moves the row: the other
rows make room as the finger passes them, the dragged row is tinted
with the accent colour, and within 56 px of the top or bottom edge of
the scrolled page the list scrolls (faster nearer the edge), so a song
can travel the whole list in one drag. The order is saved **once**,
when the finger is lifted: one `createPlaylist` with `playlistId`
([playlists](#playlists-playlist_editpy)), or one `Player.move` for
Next Up. A playlist page keeps its songs and scroll position while it
fetches the saved version; if saving fails, a toast says so ("Can't
save the order: …") and the page shows the server's order again.

Only the handle starts a drag: its gesture claims the touch at once,
so the scrolled window, the row's swipe, long press and tap give it
up, while a drag anywhere else on the row still scrolls or swipes. The
dragged row itself never leaves the list (its neighbours are moved
around it), so it keeps its touch; rows move once per frame on the
list's frame clock, after the last frame's layout, so the place under
the finger is never read from a stale layout. If Next Up is filled
again during a drag (the next song starts), the drag ends without a
move. A playlist page that fetches a new version during a drag (the
answer to the last save, or the outbox sending a waiting edit) keeps
the rows under the finger and shows that version when the drag ends
without a move; after a move the save fetches a newer one anyway. Only
the finger that started a drag moves the row: a second finger on
another handle does nothing. Menus and swipes act on a row's current
place (`row.index`), and the page's Play, Shuffle and menus play the
order shown.

The menu's Move to Top / Up / Down / Bottom remain for keyboard and
screen-reader users; in a playlist the row moves at once and the order
is saved the same way.

# Likes (`favourites.py`)

Navidrome's "starred" songs, albums and artists[^nd-ann]. Nauta loads
the ids once with `getStarred2` after sign-in and keeps them current;
a change shows at once ("changed") and is undone if the server refuses.
Likes and unlikes that wait in the [outbox](outbox.md) count from the
start, before and without an answer of the server, and go on top of its
list, as does what was sent while the list was on its way (#166).
Until the first list is there, a song's page data on the phone says
whether it is liked, except for what was unliked here since.
Unliking (the star or the song menu) acts at once; its toast "Removed
from Likes" offers Undo, which likes the item again (GNOME HIG: undo,
not confirm; #69). The same short text for songs, albums and artists:
a longer one is cut beside Undo at 360 px.
The star sits on album and artist pages and on Now Playing.
**Liked Songs** is the first row of the Playlists view: liked songs
with Play and Shuffle, then liked albums and artists. It reloads after
the server has saved a change ("saved"), not before, or it would show
the old list.

# Playlists (`playlist_edit.py`)

- New: `createPlaylist` with `name` and `songId`s.
- Add: `updatePlaylist` `songIdToAdd` (at the end).
- Remove, one song or several selected ones (`playlist_remove.py`):
  `updatePlaylist` with a `songIndexToRemove` (0-based)[^nd-pls] for each.
  The server's list is read just before and each song removed from its
  place there, as the list may have changed since it was shown. The
  rows go at once, the songs only on this phone too; when the server
  refuses, all of them come back
  ([outbox](outbox.md#playlist-edits-and-the-conflict-rule), #193). The toast "Removed “…”" or "Removed 3 songs"
  offers Undo (#69): an `insert-songs` edit that reads the server's songs,
  puts these back at their old indexes and saves the list like a new order,
  so edits made meanwhile stay and it needs no conflict check
  ([outbox](outbox.md)). `updatePlaylist` can only add at the end.
- Rename: `updatePlaylist` `name`.
- New order: `createPlaylist` with `playlistId` and all `songId`s, which
  **replaces** the songs[^nd-pls]; the Subsonic API has no move. The
  server's list is read just before and put in the page's order (a
  `reorder` edit, [outbox](outbox.md)), as the page may not show the last
  edit yet (#186).
- Delete: `deletePlaylist`, after a confirmation.

Smart playlists and playlists of other users come with OpenSubsonic
`readonly: true` or another `owner`[^nd-resp]; they offer none of this
and are not listed in "Add to Playlist". Playlist folders, collaborative
playlists and cover uploads are not in the API.

# Album orders (`main_page.py`, `library.py`)

The sort button in the header (Albums view only): Recently Added,
Recently Played, Most Played, Name, Artist, Liked, Random
(`getAlbumList2` types). The choice is kept in `account.json`
(`album_sort`). Random loads one page only, as every page is new
random albums.

# Radio and discovery (`artist.py`, `actions.py`)

- **Song Radio**: the song, then `getSimilarSongs2` for it; **Album
  Radio** and **Artist Radio** play `getSimilarSongs2` for the album
  or artist id.
- Artist page: **Popular** (`getTopSongs` with the artist's name, 5
  songs), **Discography** ([artist discography](discography.md)) and
  **Fans Also Like** (`getArtistInfo2` `similarArtist`).

Navidrome finds these through an agent such as Last.fm[^nd-browse];
without one the lists are empty: the sections are hidden and the radio
says "No similar songs". Not yet tried against the owner's server.

# Verified (2026-11-04, cloud container)

Against the demo server, which implements these calls like Navidrome
(likes and playlists change its state): `tests/test_library_api.py`
(repeated ids, playlist create / add / remove / reorder / rename /
delete, discovery, lyrics, album orders) and `tests/test_library_ui.py`
(menus and their actions, the swipe's thresholds, the album star,
playlist dialogs, Liked Songs, the artist page, the kept album order).
Screenshots at 360×720 and 1000×700. Reordering (2026-12-07):
`tests/test_reorder.py`, and real pointer drags (XTest on Xvfb, X11
backend) in a playlist, to the bottom edge and in Next Up; Broadway
(the screenshot script) stops sending motion once the pointer leaves
the pressed widget, so it can't show a drag. Not yet tried on the
phone's touchscreen ([owner checks](owner-checks.md#drag-to-reorder-72)).
Review of #112 (2026-12-08): a real drag with a reload in the middle
(XTest) and two handles' gestures in `tests/test_reorder.py`.

[^nd-pls]: Navidrome core/playlists/playlists.go
[^nd-ann]: Navidrome server/subsonic/media_annotation.go
[^nd-browse]: Navidrome server/subsonic/browsing.go
[^nd-resp]: Navidrome server/subsonic/responses
