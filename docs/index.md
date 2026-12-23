---
okf_version: "0.2"
---

# Nauta knowledge bundle

[Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
(OKF v0.2) bundle of this app. Shared Phosh knowledge lives in
[../../phosh-toolkit/docs/index.md](../../phosh-toolkit/docs/index.md).
Change history: one file per entry in [log.d/](log.d/), earlier entries
in [log.md](log.md).

# Plan

* [Roadmap](roadmap.md) - Goals and exit criteria of the milestones; the work items are GitHub issues.
* [Owner checks](owner-checks.md) - What only the owner can check or do (phone, own servers, toolkit tag), per closed issue.

# Design

* [Visual design](design.md) - Stock libadwaita with Nauta's sea-teal accent, the screens and the player bar, with a review checklist.
* [Connection](connection.md) - Local address only on a listed home Wi-Fi, remote address elsewhere, client certificates, password in the keyring and in request bodies only.
* [Playback](playback.md) - Play queue and its editing, repeat and shuffle, the queue kept across restarts, streaming through the local media proxy as POST, quality per route, volume normalisation, scrobbling, sleep timer, lyrics, playing in the background and the notification that quits when swiped away.
* [Library features](library.md) - Song and album menus, selecting several songs, the swipe to queue, likes and Liked Songs, playlist editing, album orders, radio, popular songs and similar artists.
* [Subsonic API](subsonic-api.md) - The calls Nauta uses, read from Navidrome's source at a recorded commit.
* [Offline listening](offline.md) - Albums, playlists and Liked Songs kept on the phone: the Download button, the index and files, sync with the server, the download settings (quality, networks, space limit, storage, Remove All), Offline Mode, the Downloaded toggle and pages read from the phone, and what the later offline issues add.
* [Local music](local-music.md) - Songs from folders on the phone in the library: Music Folders, the scanner and its index, albums, the match with songs the phone and the server have, the phone's and the server's pages and playing, the server's lists read in the background, Refresh Library, the demo folder, the use without a server account; what of #116 is still to do.
* [Uploads](uploads.md) - Songs only on this phone copied to the server's music folder through WebDAV: Upload to Server, the path, the list, the wait for the server's scan and the hand-over of likes, playlist entries and plays.
* [Smart downloads](smart-downloads.md) - Music played recently and often kept on the phone by itself: the switch and Songs to Keep, the choice from the phone's play history, the server's play counts and Liked Songs, the automatic playlist, and making room for the user's own downloads.
* [Offline plays, likes and playlist edits](outbox.md) - What is kept while the server cannot be reached (plays with their time, likes, playlist edits and new playlists), where, how and when it is sent, and the playlist conflict rule.
* [Finding new music](downloads.md) - Search YouTube Music (songs, albums, playlists) or YouTube and download songs, whole albums or playlists into the library through the user's own MeTube, reached with the same route, certificate and proxy login.
* [Play on another device and listen together](connect.md) - The sync service and its protocol, groups, clock and drift, the client's link and follower, the Devices dialog, the join link and its QR code, running the container, the demo devices.
* [Artist discography](discography.md) - Albums, singles and EPs from MusicBrainz on the artist page, marked when in the library; a single's song plays from the album that holds it; missing releases download through MeTube.

# Development

* [Bundled dependencies](dependencies.md) - phosh-toolkit's shared package and the Noto Sans CJK font (the runtime has no CJK font); everything else comes from the GNOME runtime.
* [Release channels](release-channels.md) - Stable from tags, nightly from main, releases and store screenshots from the demo library.
* [Closed pages are freed](closed-pages.md) - How Nauta uses the toolkit's `phosh_toolkit.closing` to free closed pages and dialogs, which of its own parts need more than that, and what a new page has to observe.
* [Development environment](dev-environment.md) - Blocked hosts, host packages, how to run, test, screenshot and build.

# Decision records

* [Decisions](decisions/index.md) - Name, licence, credentials in form bodies, new music through MeTube, albums and playlists searched from the phone, no share links, playing on other devices and listening together.
