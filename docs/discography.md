---
type: Concept
title: Artist discography (albums, singles and EPs)
description: How the artist page shows the artist's whole discography from MusicBrainz like streaming apps do, marks what the library has, plays a single's song from the album that holds it, and downloads missing releases through the user's MeTube.
tags: [discography, artist, musicbrainz, cover-art-archive, downloads, library]
resource: ../nauta/discography_view.py
generated: { by: claude-code/2.1.337, at: 2026-12-06T21:30:00Z }
sources:
  - id: mb-ws2
    resource: https://musicbrainz.org/doc/MusicBrainz_API
    title: MusicBrainz API (ws/2) - search, browse, release-group types, fmt=json
  - id: mb-rate
    resource: https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting
    title: MusicBrainz API rate limiting - one request per second, a meaningful User-Agent, 503 when over the limit
  - id: caa
    resource: https://musicbrainz.org/doc/Cover_Art_Archive/API
    title: Cover Art Archive API - /release-group/<mbid>/front-250 and front-500
  - id: mb-licence
    resource: https://musicbrainz.org/doc/About/Data_License
    title: MusicBrainz data licence - core data CC0, cover art from the Cover Art Archive (read 2026-12-06)
  - id: navidrome-mbid
    resource: https://github.com/navidrome/navidrome/tree/master/server/subsonic
    title: Navidrome Subsonic responses - a song's musicBrainzId is its MusicBrainz recording id
---

# Artist discography

Issue #81. On the artist page, the section under Popular is
**Discography**, with two tabs: **Albums** and **Singles and EPs**, the
way Spotify and YouTube Music show an artist. The first six releases of a
tab are shown, newest first. **Show All N** opens a page with all of them.

## Where the releases come from

`nauta/musicbrainz.py` asks MusicBrainz's web service [^mb-ws2]:

1. `artist?query=artist:"<name>"`: the best hit with a score of at least
   90 whose name or alias matches. An artist `musicBrainzId` from the
   server is used as is.
2. `release-group?artist=<id>&type=album|ep|single`, paged: releases
   with a secondary type (live, compilation, remix, soundtrack, …) are
   left out, like streaming apps do on the main tabs.
3. `release?release-group=<id>&inc=recordings` when a release is opened:
   the earliest official release with media gives the track list with
   recording ids.

Requests are spaced 1.1 s apart, send Nauta's `User-Agent`, and retry a
`503` twice (after 2 and 5 s) [^mb-rate]. Answers are kept for the
session. Covers come from the Cover Art Archive (`front-250`/`front-500`)
[^caa] and are cached under the cache folder `releases/`. A release
without a cover is not asked for again.

Why MusicBrainz rather than Lidarr or the music server:
[decision](decisions/musicbrainz-discography.md).

## What the library has

`nauta/discography.py`, no GTK. The library albums of the artist come
with their songs (`getAlbum`). A release's track is in the library when:

- a library song has the same recording id [^navidrome-mbid]
  (Picard, beets and Lidarr write it). A song **with** a recording id is
  matched by it only, so "Beacon (Night Version)" is not the album's
  "Beacon";
- otherwise a library song **without** a recording id has the same title.
  Brackets naming an edition or a featured artist (`Deluxe`, `Remastered`,
  `feat.`, …) and punctuation are ignored; "(Acoustic)" is kept.

An album release is the library album of the same title. When the library
has several of that title (two self-titled albums, an album and its deluxe
edition), it is the one of the release's year (`originalReleaseDate`, else
`year`); among those left, or when none has that year, the one of exactly
the release's name (taggers give a deluxe edition the original's year too),
else the first one. Those no release stands for stay under Albums like the
ones below (#230). A library album of the year of another release of that
title is that release only: with the "Ann" of 1994 in the library, the
"Ann" of 2001 is not "In Library" and opens its release page (#232). An
album whose year is unknown or no release's (a deluxe edition of 2014
alone) still stands for the title, and so it does for a release without
a year. A single or EP
is that only when the artist has no album release of the same title: a
title-track single ("Low Tide" next to the album "Low Tide") has other
songs (B-sides) and opens its own release page, not the album. A single counts
as "In Library" when its title song is there, wherever it is. Library
albums that are no release (own compilations, an "Einzeltitel" folder,
albums MusicBrainz doesn't know) stay under Albums with "In Library".

Nothing is stored twice: a single whose song is on an album plays the
album's file.

## Opening a release

- A release that is a library album opens the library's album page.
- Any other release opens a release page (`nauta/release.py`): cover,
  type, year, "N in your library", the songs. The ones the library has
  play (Play, Shuffle, the song menu); the others are greyed out with
  "Not in your library".
- **Add to Library** (`list-add-symbolic`, only when songs are missing)
  searches YouTube Music's albums for "<artist> <title>", takes the
  result with the same title and the artist in its subtitle
  (`youtube_music_match`), lists it through MeTube and sends it as one
  album ([finding new music](downloads.md)). Of several such results it
  is the first with the release's year at the end of the subtitle, if it
  is of exactly this artist (not "Someone Else" for "Someone") and of the
  first result's kind (not the title track's single for the album); when
  there is none, or MusicBrainz knows no year, the first one, because
  YouTube Music often gives a reissue's year. No match: a toast and the Find New Music
  page with that search. No MeTube server set up: its setup page.

## Without MusicBrainz

Offline, in Offline Mode (nothing is sent: `MusicBrainz.quiet`,
[offline](offline.md#offline-mode-and-the-phone-as-library)), when
MusicBrainz is unreachable or doesn't know the artist, the section stays
as before: heading **Albums** with the library albums and their year.
Next to releases a library album says "<year> • In Library".

The library albums' songs (`getAlbum` per album) and the MusicBrainz
answers are fetched at the same time; the discography appears once both
are there.

## Licences

The discography uses MusicBrainz core data (artists, release groups,
releases, recordings, track lists), which is CC0 [^mb-licence]: no
attribution is required. Covers come from the Cover Art Archive; the
images belong to their rights holders and are shown, not stored beyond
the cache. The About dialog credits both under **Discography**, as the
firm's licensing rule asks for data sources.

## Hosts

`musicbrainz.org` and `coverartarchive.org` (which redirects to
`archive.org`). Both answered from the owner's device on 2026-12-06.

## Demo and tests

`nauta/demo_musicbrainz.py` serves an invented discography of the demo
artist Harbour Lights (`tests/data/demo/musicbrainz.json`): the three
library albums, an album the library lacks ("Saltwater Letters", which
the demo YouTube Music finds), the single "Beacon" whose song is on
"Low Tide" (same recording id), an acoustic single and an EP. The six
"Low Tide" songs of `library.json` carry recording ids. Tests:
`tests/test_discography.py` (client, matching, albums of one name) and
`tests/test_discography_ui.py` (tabs, release page, play from the album,
download through the demo MeTube). An autouse fixture in
`tests/conftest.py` points the real client at an address where nothing
listens, so a window made without the stand-in (`test_ui.py` opens an
artist page) never asks musicbrainz.org.
