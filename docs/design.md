---
type: Concept
title: Visual design
description: Stock libadwaita with Nauta's sea-teal accent, the screens at 360 px and on the desktop, and the review checklist.
tags: [design, accent, adaptive, libadwaita]
resource: ../nauta/style.css
generated: { by: claude-code/2.1.317, at: 2026-11-04T14:00:00Z }
---

Nauta follows the toolkit's [visual design](../../phosh-toolkit/docs/design.md)
and [adaptive UI](../../phosh-toolkit/docs/adaptive-libadwaita.md) rules.

# Accent

Sea teal `#127a8a` with white text (contrast 5.0:1), set only through
`--accent-bg-color`/`--accent-fg-color` in `style.css` (plus
`@define-color` for libadwaita 1.5 hosts)
([one accent per app](../../phosh-toolkit/docs/decisions/app-accent-colours.md)).
Light and dark follow the system; Preferences → General → Style offers
Follow System / Light / Dark (`phosh_toolkit.style`). The metainfo
branding colours are `#9fdde6` (light) and `#0d4f59` (dark).

# Words: Download and Add to Library (#68)

One meaning per term and icon (HIG):

- **Download** (`folder-download-symbolic`) means keeping music on
  this phone for offline listening ([offline](offline.md)): Download,
  Downloaded, Remove from This Phone. The Downloaded filter has its own
  icon (`drive-harddisk-symbolic`, #128).
- **Add to Library** (`list-add-symbolic`) means sending a song, album
  or playlist to MeTube, which saves it on the server for Navidrome
  ([finding new music](downloads.md)): the row buttons, "Add All to
  Library", the release page's button; after a tap
  `object-select-symbolic` / "Adding to Library". MeTube's list is
  **Library Requests** (`document-send-symbolic`), its running items
  "In Progress" with "Fetching · 42 %". Toasts put the meaning first,
  because AdwToast cuts its title off after about 33 characters at
  360 px: "Adding to Library: “…”", "Added to Library: “…”" (MeTube
  saved it in Navidrome's music folder; it shows up after Navidrome's
  next scan, as the setup page says), "Can't add “…”: …". Preferences
  → **New Music** (`system-search-symbolic`) holds the MeTube server.
- Find New Music's empty page, its setup page and the Search view's
  Find New Music row ("Look for “…” to add to your library") use
  `system-search-symbolic`, not the download arrow.

Code names stay (`downloads.py`, `DownloadsPage`, `row.download`):
MeTube does download, on the server.

# Screens

| Screen | Narrow (≤ 700 sp) | Wide |
|---|---|---|
| Setup | icon, "Welcome to Jukebox", the Server group (Home Network only when already set, [connection](connection.md#sign-in-and-the-password)); Connect in the bottom bar (`suggested-action`, 44 px, `.nauta-bottom-button`), below it Use Without a Server (`flat`, [local music](local-music.md#without-a-server)); main menu with Report a Problem…, What's New and About | clamped |
| Sign In | user name, password or API key; Sign In in the bottom bar | clamped |
| Library | Albums / Artists / Playlists / Search in an `AdwViewStack`, switcher at the bottom (`AdwViewSwitcherBar`) | switcher in the header |
| Albums | two columns of cover cards (`GtkGridView`, recycled) on the window background like the other views (`gridview.nauta-grid { background: none; }`, not the grid view's own sheet, #127) | as many columns as fit |
| Library header | Downloaded filter toggle (`drive-harddisk-symbolic`, "Show Downloaded Only"; also on Liked Songs and Search). `folder-download-symbolic` means only the Download action and the downloaded mark (#128) | same |
| Main menu | Refresh Library first (F5; no pull to refresh, [local music](local-music.md#refresh-library)), then Offline Mode, Find New Music, Devices and Listening Together, Preferences, Report a Problem…, [What's New](release-channels.md#whats-new-in-the-app), About, Quit | same |
| Albums header | sort button (`view-sort-descending-symbolic`) beside the main menu, Albums view only | same |
| Playlists | Liked Songs, Smart Downloads (while switched on, subtitle "Automatic · n songs") and the New Playlist… row (an `AdwButtonRow`: it opens a dialog, so no chevron, #73), then the playlists (`boxed-list`); without a server only Liked Songs ([local music](local-music.md#without-a-server)) | clamped to 800 px |
| Album, playlist | cover 200 px, title, artist (flat button in the accent colour with `go-next-symbolic`, so touch screens show it opens the artist, #73), details; Play and Shuffle pills of equal width whose labels ellipsize, so the page never needs more than 360 px (#66, `tests/test_phone_width.py`); below them one row of 44 px flat buttons: star (album), Download, "⋮"; song list (the artist under a song only when it differs from the album's, #73) with a download mark (`folder-download-symbolic`, 14 px) on downloaded songs and "⋮" per row | same, clamped to 900 px |
| Select Songs | the list again with round check buttons (`selection-mode`) and no "⋮"; "3 Selected" as title and a Select All toggle (`edit-select-all-symbolic`: a label left the count no room at 360 px) in the header; bottom bar with four flat buttons, icon over caption because touch shows no tooltip: Play Next, Queue, Playlist, More ([selection](library.md#selection)) | list clamped to 900 px, bar to 600 px |
| Liked Songs | star placeholder as cover, Play and Shuffle, Download button, songs, liked albums and artists | same |
| Smart Downloads | clock placeholder as cover, "Automatic · n songs", Play and Shuffle, a line that the app chooses the songs, the songs; no edit, Download or delete ([smart downloads](smart-downloads.md)) | same |
| Artist | name (`title-1`), star and Artist Radio pill, Popular (5 songs, each with its album; the artist only when it differs, #73), album cards with year, Fans Also Like | same |
| Search | the library's fourth view ([search](#search-70)): search entry at the top of the view, focused when the view is chosen while it is empty and by Ctrl+F; Songs (the first 5, Show All), Artists, Albums as rows with a 40 px cover, then a Find New Music row | entry clamped to 500 px, results to 900 px |
| Now Playing | cover, title and artist left-aligned with the Devices button (with a sync service) and the star, 44 px each, beside them and, under the artist, where the music plays in the accent colour (#94), slider, shuffle / previous / play / next / repeat (44 px each, Play 64 px, 8 px apart; active modes in the accent colour), sleep timer note, Next Up with Clear; Lyrics and "⋮" in the header | from 900 sp (`AdwBreakpointBin`) Next Up in a column of its own beside the player, which is centred in the height (#73); while Next Up is empty that column is hidden and the player is centred in the window; below that one column clamped to 600 px |
| Lyrics | lines as `title-4`, dimmed; the current line in the accent colour | clamped to 700 px |
| Add to Playlist | `AdwDialog` (bottom sheet on phones): New Playlist…, the editable playlists | 420×520 |
| Find New Music | search entry in the header (placeholder "Search YouTube", short enough for 360 px, #73), YouTube Music / YouTube toggle and, for YouTube Music, Songs / Albums / Playlists (linked buttons, the second row in a revealer); songs with an Add to Library button, albums and playlists as rows that open their page; Library Requests button in the header | clamped to 800 px |
| Album or playlist | title (`title-2`), details and song count (`dimmed`), "Add All to Library" pill (`suggested-action`), songs with an Add to Library button each | clamped to 800 px |
| Library Requests | MeTube's running ("In Progress") and finished downloads to the server with cancel / remove | clamped to 800 px |
| Set Up MeTube | intro, the connection form for MeTube, audio format, Connect | same |
| Downloads and Uploads | Preferences → Offline → Downloads: Uploads (one row per album, `transfer_row`: title, status, 44 px Pause / Resume / Try Again and Cancel, a bar), In Progress, Downloaded; "Downloaded Music" without uploads ([uploads](uploads.md)) | clamped to 700 px |
| Devices | `AdwDialog` (bottom sheet on phones): Play On (this device, the account's other devices, a check where it plays), the volume there while this device is the remote, Listen Together (Start a Session, Join with Code); in a session the code (`title-1`), its QR code (198 px, always dark on white so that cameras read it, #92), who listens, Leave or End Session ([devices](connect.md)) | 420×600 |

Every page is pushed onto one `AdwNavigationView`, so the swipe back
closes it. The player bar sits below the navigation view, outside the
pages, and hides on Now Playing. Its buttons are 44×44 px side by side
without gaps, so the title keeps its room (#151,
`tests/test_phone_width.py`). With a sync service set up it has the
Devices button (`audio-speakers-symbolic`) and, while music plays
elsewhere or together, a third line in the accent colour ("Playing on
Legion Go", "Listening together · 3"), cut off at 360 px for long device
names. Now Playing shows the same line, wrapped, and the same button beside
the star, next to that line; a third button in the header would leave the
title no room at 360 px (#94).

Pages that can be opened more than once (album, artist, playlist,
release, Now Playing, Find New Music, …) carry no navigation tag:
`AdwNavigationView` refuses to push a page whose tag is already on the
stack (only an `Adwaita-CRITICAL` on stderr), so with a fixed tag
"Fans Also Like" on an artist page did nothing (#85). Only the root
pages (`main`, `setup`, `sign-in`) keep one.

# Search (#70)

Search is the fourth view of the library (`search_view.py`), not a
page opened from a header button: on the phone it sits in the bottom
bar within the thumb's reach ([thumb reach, rule 10](../../phosh-toolkit/docs/adaptive-libadwaita.md)),
on the desktop in the header switcher. Ctrl+F (and `app.search-for(s)`
for screenshots) goes back to the library and chooses it; Ctrl+1 to
Ctrl+4 choose the views. The Downloaded toggle of the header applies to
it like to the other views.

The breakpoint is 700 sp, not 600 sp: between them the header switcher
cut its four labels ("Alb…", "Sea…") with the Albums sort button beside
the menu (`test_the_four_views_fit_the_header_switcher`). A phone in
landscape (720 px) keeps the switcher in the header. `search()` and
`app.search-for` ask the server once: the entry's delayed
`search-changed` for the text already searched is ignored.

Results come in the order people play: Songs first (the first five,
"Show All" lists the rest in place; a tap plays all found songs from
that one), then Artists, then Albums as compact rows instead of
220 px cover cards, so the first song is at the top and not below the
fold. Every result list ends with a Find New Music row that takes the
query along (insensitive offline, "Not available offline"); "No
Results" keeps its Find New Music button. Album rows use the same
40 px cover as song and artist rows (the issue suggested 48 px), so the
three lists line up.
"Show All" is a flat button 44 px high (touch target) at the end of
the Songs title. Like the other views the Search view has `phone`
(a scan of the music folders searches the phone again) and drops its
connection handler when the main page closes at Sign Out (answers
still on their way are dropped). Choosing the view focuses the entry
only while it is empty: back to results already found, the on-screen
keyboard would cover them.

Song rows: "⋮" (`view-more-symbolic`, flat) at the end; a long press
or right click opens the same `GtkPopoverMenu`. Swiping a row right to
left uncovers an icon on `.nauta-swipe` (accent background); see
[library features](library.md#swipe-swipepy).

Covers are rounded (`.nauta-cover`, 8 px) on a faint tile until they
load; the placeholder is a symbolic icon with the `dimmed` class (not a
hand-set opacity, so high contrast can override it). No Navidrome
branding.

# Rotating keeps the place (#168)

When the breakpoint applies or unapplies, `AdwBreakpointBin` hides the
window's content for a frame and GTK gives the lost focus to the next
widget in the tab order. A list that gets it scrolls to its focused row:
the Artists list was at its top after every turn back to portrait (the
Albums grid was spared because its sort button comes first). So the content
takes no focus until it is shown again (`nauta/layout_focus.py`,
`LayoutFocus`), and nothing is focused after a rotation. Only a text field
gets the focus back, with its cursor, so typing a search goes on.
Measured with GTK 4.14.5 and libadwaita 1.5; libadwaita 1.10 hides the
content in the same way (read in `src/adw-breakpoint-bin.c`, not run).

# Review checklist

Run the toolkit's checklist; for Nauta also: no horizontal scrolling at
360 px with long titles (labels ellipsize), the player bar does not
cover the last row (it is a bottom bar, not an overlay), icon-only
buttons (search, menu, play, next, previous) have tooltips and
accessible labels (GTK 4 reads the tooltip only as the description).
Texts use US English and proper Unicode: the remaining time on Now
Playing starts with a minus sign (−, U+2212), not a hyphen.
