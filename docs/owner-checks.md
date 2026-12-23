---
type: Plan
title: Owner checks
description: What only the owner can do or check (the phone, their Navidrome and MeTube, a toolkit tag), per closed issue, as short checklists.
tags: [plan, owner, on-device, checklist]
generated: { by: claude-code/2.1.330, at: 2026-11-22T12:00:00Z }
---

# How to use this list

Issues whose remaining work needs the real phone, the owner's server or
account, a secret or an upstream project were closed with everything
else done; what is left is here. Nothing below has been run by an agent.
Write the result into the linked doc and tick the box (or delete the
section) in the same commit.

# Play on another device and listen together (#86)

The sync service and the app were tested in the cloud container only
([devices](connect.md#checked)).

- [ ] Tag the service's first release so the image is built and pushed
  (owner only: tags), then run it next to Navidrome
  (`server/compose.example.yml`) behind Pangolin with Navidrome's policy:

  ```sh
  git tag sync-v0.1.0
  ```

  ```sh
  git push origin sync-v0.1.0
  ```

- [ ] After the tag's workflow run, pull the image on the Docker host
  without a registry login. A new GitHub package can start private;
  then set `nauta-sync` to public in its package settings.

  ```sh
  docker pull ghcr.io/nexumia-de/nauta-sync:0.1.0
  ```

- [ ] Preferences → Devices on the phone and the Legion Go: the address,
  Status "Connected as …".
- [ ] The phone hands playback to the Legion Go and back (speaker button
  in the player bar); pause, next, seek and volume from the phone.
- [ ] Two phones listen together over mobile data: start, join with the
  code, let in; both play the same place (by ear); a guest adds a song;
  leave and end.
- [ ] The second phone's camera app scans the QR code under the code (#92)
  and offers to open the link; Jukebox asks "Join Listening Session?",
  also when it was not running, and the host lets it in
  ([the join link](connect.md#the-join-link)).

# Drag to reorder (#72)

On the phone's touchscreen, with the Flatpak from the first release
with #72, in an own playlist of 15 or more songs and in Next Up:

- [ ] Dragging by the handle (⠿ at the row's start) moves the row and
  the list scrolls near the top and bottom edge.
- [ ] A vertical flick elsewhere on a row still scrolls, a right-to-left
  swipe still runs the row's swipe, a long press still opens the menu.
- [ ] A swipe held for a second before the finger is lifted opens no menu
  and still runs its action (#192).
- [ ] The playlist's new order is still there after leaving and opening
  it again.

Result into [library](library.md#reordering-reorderpy).

# Battery and CPU while streaming (#7)

On the phone, screen off, with the Flatpak from the latest release.
Four runs of one hour each: Wi-Fi and mobile data, each at "Original"
and at 192 kbit/s (Preferences → Playback). Before each run: charger
off, battery above 80 %, nothing else playing.

- [ ] Battery before and after each run: (phone 2026-12-01: not testable
  by an agent – four hours of streaming, two of them on Wi-Fi, exceed the
  data budget and need the charger off)

  ```sh
  cat /sys/class/power_supply/*/capacity
  ```

- [ ] CPU time of Nauta's process at the end of each run (`TIME` column;
  divide by 3600 s for the average share of one core):

  ```sh
  ps -eo pid,time,args | grep -i [n]auta
  ```

- [ ] Write the table (route, quality, battery drop, CPU time) into
  [playback](playback.md#battery-and-cpu); if "Original" over mobile data
  costs clearly more than 192 kbit/s, lower the "Away" default there and
  in `nauta/settings.py` (`quality_away`).

# Gapless playback (#8)

Needs a change in phosh-toolkit, where the shared player lives; the
design is in [playback](playback.md#gapless-playback-8).

- [ ] (not a phone check: toolkit work and a tag) Have the toolkit's `media.Media` take a next URI and switch to it on
  playbin3's `about-to-finish` (an issue or task in phosh-toolkit), then
  tag a toolkit release.
- [ ] Then, in Nauta: pin that tag, queue the next song's proxy URL from
  `player.py` as described in playback, with the test described there.
- [ ] On the phone: a live album or DJ mix plays through without a gap
  at the song changes, at home and away.

# API key sign-in (#12)

Built and tested against the demo server; not tried against a real
Navidrome.

- [x] In Navidrome's web UI, "Players & API keys": generate a key for a
  player and copy it. (phone 2026-12-01: on the public
  `demo.navidrome.org` (Navidrome 0.65.0) for a test player made for it,
  through the API the web UI uses; player deleted afterwards)
- [x] In Jukebox, sign out (Preferences), connect, switch on "Sign In
  With an API Key", enter the user name and the key: the library shows.
  (phone 2026-12-01: release 0.4.0 in a hidden cage, fresh data
  directories: the library shows)
- [ ] Restart Jukebox: still signed in. Revoke the key in Navidrome:
  the next action shows the setup page. (phone 2026-12-01: revoking
  works – the next tap shows the setup page, but the toast said
  "password", issue #60, fixed since and tested against the demo server;
  the restart is not testable isolated, the in-memory keyring is gone
  after a restart)

# Download a large playlist (#54)

On the phone with the Flatpak of the release that has the Download
button, signed in to the owner's Navidrome.

- [ ] At home on Wi-Fi: Download a playlist of 100 songs or more; it
  finishes, the songs play with Wi-Fi off and the server stopped
  (flight mode and screen off work as when streaming).
- [ ] Over mobile data: the button says "Waiting for Wi-Fi" and nothing
  is downloaded; back on Wi-Fi it goes on.
- [ ] Add and remove a song in the playlist (in Nauta, then in
  Navidrome's web interface): the phone follows within a sync (restart
  Nauta, or wait six hours).
- [ ] Like a song with Liked Songs downloaded: it appears on the phone.
- [ ] A song that was retagged on the server without a rescan: does it
  download, or fail with a size message? (The download checks the
  length against the size Navidrome lists.)
- [ ] Write what you saw into [offline listening](offline.md#not-verified).

# Download settings (#55)

On the phone with the Flatpak of the release that has Preferences →
Offline, signed in to the owner's Navidrome. Tested against the demo
server only.

- [ ] Quality *High*: download an album at home. The files are `.opus`
  (`ls ~/.var/app/de.nexumia.Nauta/data/nauta/offline/*/songs`), play, show
  their title and artist, and take about 72 MB per hour. If they are `.mp3`
  or the album fails, Navidrome's Opus transcoding is missing: note what
  Preferences → Transcoding of Navidrome lists.
- [ ] Play a converted song with Volume Normalization on: is the volume the
  same as streaming it? If not, the file lacks the ReplayGain tags
  ([offline listening](offline.md#not-verified)).
- [ ] Change the quality with an album downloaded: the toast offers
  Download Again; the album plays all the time; after the toast the old
  files are gone. Undo during the download brings the old ones back.
- [ ] Switch off Wi-Fi, mobile data off (the default): the button says
  "Waiting for Wi-Fi". Turn *Download Using Mobile Data* on: it goes on.
  With *Only at Home*: nothing downloads away from home. (On the phone
  mobile data was seen as "not metered" before the toolkit fix in
  v0.10.0, #74; a VPN or the phone's hotspot next to mobile data waits
  for nexumia-de/phosh-toolkit#80.)
- [ ] Space Limit 1 GB with more than 1 GB in a playlist: the playlist page
  says how much is missing, the rest waits; raise the limit and it goes on.
- [ ] Remove All Downloads, Undo, then again and let the toast go: the
  storage row says 0 and the list is empty.
- [ ] Write what you saw into [offline listening](offline.md#not-verified).

# Pasted YouTube links (#42)

Tested with the MeTube stand-in only.

- [ ] (owner only, #42 and #22: the owner's report and MeTube) Which link the "does nothing useful" report came from (Share
  button = `youtu.be/…`?); if it was another form, note it in
  [finding new music](downloads.md#search) and the tests.
- [ ] On the phone, paste a `youtu.be` link and a YouTube Music song
  link into Find New Music: one "Pasted Link" row each; Add to Library puts
  the song into MeTube and later into Navidrome.

# Album and playlist search on the phone (#22)

Song search was confirmed on the phone on 2026-11-06. With the owner's
MeTube, in Find New Music on YouTube Music:

- [ ] Albums and Playlists filters: results with title and the
  "Album • Artist • Year" line. Note the system language (`hl`).
- [ ] Opening an album and a playlist lists its songs.
- [ ] "Add All to Library" on an album: every song queued in MeTube, track
  numbers set, the album appears in Navidrome. Note the folder MeTube
  used (`OUTPUT_TEMPLATE_PLAYLIST`).
- [ ] Adding a single song to the library from an album page.
- [ ] Pasting an album link (`…/browse/MPREb_…`) and a playlist link
  opens the album or playlist page.
- [ ] If YouTube Music answers differently than
  [finding new music](downloads.md#search) describes, note the
  difference there; the parser is `nauta/ytmusic.py`.

# Song search with artist and album (#67)

The search was checked against the live service from the cloud
environment on 2026-12-07 (review of #104, `hl` `en` and `de`). On the
phone, in Find New Music on YouTube Music → Songs:

- [ ] A search for a common title lists songs with "Artist • Album •
  3:12" under each title. Note the system language (`hl`) if it is
  neither English nor German.
- [ ] Adding one of them to the library puts that song (not another version) into
  MeTube and later into Navidrome.
- [ ] Searching works with the MeTube server unreachable; only Add to
  Library fails.

# Smart downloads (#58)

On the phone with the Flatpak of the release that has Preferences →
Offline → Smart Downloads, signed in to the owner's Navidrome. Tested
against the demo server only ([smart downloads](smart-downloads.md#not-verified)).

- [ ] Switch Smart Downloads on at home: within a minute Library →
  Playlists shows *Smart Downloads* with songs, most played first, and
  the storage overview has a Smart Downloads bar.
- [ ] A week of normal use, then flight mode: how much of what you want
  to hear is there? Write down what was missing (only played on another
  client, liked but never played, …).
- [ ] Space Limit just above what is on the phone, then download an
  album: smart downloads make room and the album completes; the songs
  you played on the phone last are still there.

# Plays, likes and playlist edits made offline (#57)

On the phone with the Flatpak and the owner's Navidrome; nothing here
has been run by an agent. Details: [outbox](outbox.md#not-verified).

- [ ] Switch Wi-Fi and mobile data off, play a downloaded song past
  half, like a song, remove a song from a downloaded playlist; switch
  the network on. The play count, the like and the playlist change in
  Navidrome's web interface within a minute.
- [ ] Edit a playlist offline, change it in the web interface, go
  online: the toast says the playlist changed on the server and the
  web version stays.
- [ ] `scrobble` with several `id` and `time` is accepted by the
  installed Navidrome (the play counts rise by the number of plays).

# Offline Mode on the phone (#56)

On the phone with the Flatpak and the owner's Navidrome; nothing here
has been run by an agent. Details: [offline](offline.md#offline-mode-and-the-phone-as-library).

- [ ] Download a playlist and an album. Switch on flight mode, turn the
  screen off and play the playlist: the lock-screen controls (play,
  pause, next, previous, the cover) work and the songs go on one after
  the other.
- [ ] Start the app in flight mode: the banner says "Offline · Playing
  downloads", Try Again after switching flight mode off finds the
  server, the albums, artists and playlists are the downloaded ones.
- [ ] Offline Mode on with Wi-Fi on: nothing reaches the server (look at
  Navidrome's log), the banner says "Offline Mode · Playing downloads",
  and after quitting and starting the app it is still on.
- [ ] Offline, a song that is not downloaded is greyed out and skipped
  in a queue made online.
- [ ] Downloaded toggle online (albums, artists, playlists, Liked Songs,
  search) shows only what is on the phone.

# Adopt phosh-toolkit v0.8.1

Done on 2026-11-22: pinned to `v0.8.1` (commit `1910057`), which adds
"Report a Problem…". Nothing in the required checks changes.

- [ ] On the phone: main menu, Report a Problem…, with and without a
  GitHub token (Open on GitHub opens the filled-in form). (phone
  2026-12-01: the dialog opens from the main menu at 360×720 with Kind,
  Title, What happened, GitHub Token and "Open on GitHub"; the button was
  not pressed – it starts the owner's browser; owner only with a token)

# Adopt phosh-toolkit v0.7.0

Done on 2026-11-22: the manifest and the three reusable workflows are
pinned to `v0.7.0` (commit `13275a7`); the toolkit's `run_until` now
prints all thread stacks when a UI test times out.

- [ ] (owner only: repository settings) The required checks in `.github/rulesets/main.json` still name
  `flatpak / REUSE compliance`, `flatpak / Build (x86_64)` and
  `flatpak / Build (aarch64)`; those jobs keep their names in v0.7.0,
  so nothing breaks. Switching to the aggregate `flatpak / Flatpak OK`
  (toolkit `docs/branch-protection.md`) is optional and needs the
  ruleset imported again in the repository settings.

# Download folder (#117)

On the phone, with the Flatpak from the first release with #117:

- [ ] Preferences → Offline → Download Folder: choose a folder on the
  microSD card; download an album: the files are there as
  `Artist/Album/NN Title.ext`, the file manager and another player show
  them.
- [ ] Smart Downloads write into the card as well.
- [ ] Take the card out while a download runs: the banner says the folder
  is not available, the downloaded songs of the card are not playable
  (greyed offline); put it back: the downloads go on and play again.
- [ ] Move Downloads from *In the App* to the card and back (the rename
  over the target and the directory sync on FAT/exFAT are not tried on a
  card yet).

Result into [offline](offline.md#download-folder-117).

# Route switch during the first request of a song

On the phone, with the Flatpak from the first release with toolkit v0.13.1:

- [ ] Start a song that is not downloaded or cached, on a slow
  connection if possible, and switch from Wi-Fi to mobile data (or back)
  while it is still starting: the song starts or goes on after a moment,
  without a restart of the app. The reroute cuts requests that wait for
  the server, so playback must resume at the new address.

Result into [connection](connection.md).

# Play cache (#82)

On the phone, with the Flatpak from the first release with #82 and a
streaming quality of Original:

- [ ] Play a song to the end, then switch on flight mode and play it again
  from History or Next Up: it plays.
- [ ] Preferences → Offline: the Play Cache bar grows with what was
  played; Clear Cache empties it; a size of 250 MB keeps about that much.
- [ ] Skipping through songs does not fill the cache with half songs.

Result into [offline](offline.md#play-cache-82).

# Local music (#116)

On the phone, with the Flatpak from the first release with #116:

- [ ] `~/Music` with a few albums: Preferences → General → Music Folders
  lists it; after a moment On This Phone shows the albums with their covers,
  and a song plays with the screen off and in flight mode.
- [ ] A folder on the microSD card added with Add Folder…: its songs appear;
  taking the card out makes the folder "Not available" and the songs go.
- [ ] Note how long the first scan of your `~/Music` takes and whether the
  app stays responsive (the scan reads each file with GStreamer; if it is
  too slow, the issue says to try `mutagen`).
- [ ] Online with your server: albums only in `~/Music` appear in Albums
  (Name order) and Artists; an album the server has too shows once, its
  songs carry the "On this phone" mark and play from the file. The Albums
  page shows at once and the local albums join it a little later (#134): note
  how long that takes with your library.
- [ ] While they join, scroll through Albums: the list does not jump. Main
  menu → Refresh Library shows a file just copied into `~/Music`.
- [ ] Scroll Artists and Albums, rotate the phone and rotate it back: both
  lists are where they were (#168).
- [ ] Without a server (#132; Sign Out first, or the Nightly app): Use Without a
  Server shows your `~/Music`, plays in flight mode and is still there after a
  restart; Preferences → General → Connect to a Server… and signing in adds the
  server's music. Songs liked before are still in Playlists → Liked Songs, and
  those the server has too get their star there (another client shows it).

Result into [local music](local-music.md).

# Uploads (#118)

On the phone, with the Flatpak from the first release with #118, and a
WebDAV folder on the server ([how](../../phosh-toolkit/docs/uploads.md#server-setup-for-the-owner)):

- [ ] Preferences → Connection → Uploads: address and login, Test Upload
  Folder says "The upload folder is ready"; Save and Reconnect.
- [ ] Like a song of an album only on the phone, put it into a playlist and
  play it; album menu → Upload to Server. After a minute the album is in
  another client, with the like, the playlist entry at its place and the play.
- [ ] The album shows once in Nauta and still plays in flight mode.
- [ ] Switch Wi-Fi off during an upload: the list says "Waiting for Wi-Fi";
  it goes on with Wi-Fi.

Result into [uploads](uploads.md).
