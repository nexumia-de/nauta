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

# Screens

| Screen | Narrow (≤ 700 sp) | Wide |
|---|---|---|
| Library | Albums / Artists / Playlists / Search in an `AdwViewStack`, switcher at the bottom (`AdwViewSwitcherBar`) | switcher in the header |
| Albums | two columns of cover cards (`GtkGridView`, recycled) | as many columns as fit |
| Albums header | sort button (`view-sort-descending-symbolic`) beside the main menu, Albums view only | same |
| Playlists | Liked Songs, Smart Downloads (while switched on, subtitle "Automatic · n songs") and New Playlist rows, then the playlists (`boxed-list`) | clamped to 800 px |
| Album, playlist | cover 200 px, title, artist (button to the artist), details; Play and Shuffle pills of equal width whose labels ellipsize, so the page never needs more than 360 px (#66, `tests/test_phone_width.py`); below them one row of 44 px flat buttons: star (album), Download, "⋮"; song list with a download mark (`folder-download-symbolic`, 14 px) on downloaded songs and "⋮" per row | same, clamped to 900 px |
| Liked Songs | star placeholder as cover, Play and Shuffle, Download button, songs, liked albums and artists | same |
| Smart Downloads | clock placeholder as cover, "Automatic · n songs", Play and Shuffle, a line that the app chooses the songs, the songs; no edit, Download or delete ([smart downloads](smart-downloads.md)) | same |
| Artist | name (`title-1`), star and Artist Radio pill, Popular (5 songs), album cards with year, Fans Also Like | same |
| Search | the library's fourth view ([search](#search-70)): search entry at the top of the view, focused when the view is chosen; Songs (the first 5, Show All), Artists, Albums as rows with a 40 px cover, then a Find New Music row | entry clamped to 500 px, results to 900 px |
| Now Playing | cover, title and artist left-aligned with the star, slider, shuffle / previous / play / next / repeat (active modes in the accent colour), sleep timer note, Next Up with Clear; Lyrics and "⋮" in the header | clamped to 600 px |
| Lyrics | lines as `title-4`, dimmed; the current line in the accent colour | clamped to 700 px |
| Add to Playlist | `AdwDialog` (bottom sheet on phones): New Playlist…, the editable playlists | 420×520 |
| Find New Music | search entry in the header, YouTube Music / YouTube toggle and, for YouTube Music, Songs / Albums / Playlists (linked buttons, the second row in a revealer); songs with a download button, albums and playlists as rows that open their page; Downloads button in the header | clamped to 800 px |
| Album or playlist | title (`title-2`), details and song count (`dimmed`), "Download All" pill (`suggested-action`), songs with a download button each | clamped to 800 px |
| Downloads | MeTube's running and finished downloads with cancel / remove | clamped to 800 px |
| Set Up Downloads | intro, the connection form for MeTube, audio format, Connect | same |

Every page is pushed onto one `AdwNavigationView`, so the swipe back
closes it. The player bar sits below the navigation view, outside the
pages, and hides on Now Playing.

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

Song rows: "⋮" (`view-more-symbolic`, flat) at the end; a long press
or right click opens the same `GtkPopoverMenu`. Swiping a row right to
left uncovers an icon on `.nauta-swipe` (accent background); see
[library features](library.md#swipe-swipepy).

Covers are rounded (`.nauta-cover`, 8 px) on a faint tile until they
load; the placeholder is a symbolic icon. No Navidrome branding.

# Review checklist

Run the toolkit's checklist; for Nauta also: no horizontal scrolling at
360 px with long titles (labels ellipsize), the player bar does not
cover the last row (it is a bottom bar, not an overlay), icon-only
buttons (search, menu, play, next, previous) have tooltips and
accessible labels.
