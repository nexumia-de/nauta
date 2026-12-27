---
type: Reference
title: Subsonic API as Navidrome serves it
description: The Subsonic and OpenSubsonic calls Nauta uses, how authentication and errors work, read from Navidrome's source at a recorded commit.
tags: [api, subsonic, opensubsonic, navidrome, authentication]
resource: ../nauta/api.py
generated: { by: claude-code/2.1.317, at: 2026-11-04T14:00:00Z }
sources:
  - id: nd-api
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/api.go
    title: Navidrome server/subsonic/api.go (routes, sendError)
  - id: nd-mw
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/middlewares.go
    title: Navidrome server/subsonic/middlewares.go (postFormToQueryParams, checkRequiredParameters, authenticate, validateCredentials)
  - id: nd-os
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/opensubsonic.go
    title: Navidrome server/subsonic/opensubsonic.go (extensions)
  - id: nd-resp
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/responses/responses.go
    title: Navidrome server/subsonic/responses (JSON field names, error codes)
  - id: nd-stream
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/core/stream/media_streamer.go
    title: Navidrome core/stream/media_streamer.go (http.ServeContent)
  - id: nd-convert
    resource: https://github.com/navidrome/navidrome/blob/6f1a64467477b0fd97cd053db996838e64b18dbd/core/stream/legacy_client.go
    title: Navidrome core/stream/legacy_client.go (ResolveRequest), with media_streamer.go (ContentType) and resources/mime_types.yaml at the same commit
  - id: nd-order
    resource: https://github.com/navidrome/navidrome/blob/d1e7ece3242811d7865311a789fd0d743f70a14f/persistence/artist_repository.go
    title: Navidrome persistence/artist_repository.go (GetIndex, getIndexKey), with album_repository.go and helpers.go (mapSortOrder) there, utils/str (SanitizeFieldForSortingNoArticle, RemoveArticle, Clear), server/subsonic/helpers.go (sortName), browsing.go and conf/configuration.go at the same commit; the letters from github.com/deluan/sanitize at fdfd8fdfaa55 (Accents)
  - id: gonic-order
    resource: https://github.com/sentriz/gonic/blob/471e6f07375e8cffa547d2a8ff26a2364cff2e03/server/ctrlsubsonic/handlers_by_tags.go
    title: gonic server/ctrlsubsonic/handlers_by_tags.go (ServeGetArtists, ServeGetAlbumListTwo)
---

# Source

Read from Navidrome's `main` at commit `7c1e68a` (2026-11-03, after
tag v0.64.2), cloned from GitHub. The public docs
(`www.navidrome.org`, `opensubsonic.netlify.app`, `www.subsonic.org`)
and the demo server are blocked in the cloud environment
([dev environment](dev-environment.md)). The owner confirmed on
2026-11-04 that browsing and playing work against their Navidrome, at
home and on mobile data (nexumia-de/nauta#6); the calls added for the
[library features](library.md) are not yet tried there.

# Requests

- Endpoint `<base>/rest/<method>`; `.view` suffixes are optional.
- **POST with a form body** works for every call: the middleware
  `postFormToQueryParams` merges the body into the query before
  anything else runs, and Navidrome lists the OpenSubsonic extension
  `formPost`[^nd-mw][^nd-os]. Nauta sends every call this way, so no
  credential is in a URL ([decision](decisions/form-post-credentials.md)).
- Required: `u` (user, unless `apiKey` or reverse-proxy auth), `v`
  (API version, Nauta sends 1.16.1), `c` (client name, "Nauta"); Nauta
  adds `f=json`.
- `getOpenSubsonicExtensions` is registered before the authentication
  middleware and answers **without credentials**[^nd-api]. Nauta uses it
  as the probe: `openSubsonic: true`, `type` ("navidrome"),
  `serverVersion` and the extension list. It has **no server id**.

# Authentication

`validateCredentials`[^nd-mw] accepts:

| Fields | Check |
|---|---|
| `u`, `t`, `s` | `t == md5(password + s)` in hex; Nauta's choice, a fresh salt per request |
| `u`, `p` | plain or `enc:`-hex password |
| `u`, `jwt` | Navidrome's own UI tokens |
| `apiKey` | OpenSubsonic `apiKeyAuthentication`; must not be combined with `u`, `p`, `t`, `s`, `jwt` (error 43); unknown key: error 44 |

API keys belong to a player, not directly to a user: `authenticateAPIKey`
looks the key up with `Player().FindByAPIKey` and signs in that
player's user[^nd-mw]. Keys start with `nds_` (`consts.APIKeyPrefix`)
and are made in the web UI under "Players & API keys"
(`ui/src/player/ApiKeyInput.jsx`). Failed keys are rate-limited per
client IP and key. A key also works as `p` with `u`, which Nauta does
not use (it sends tokens, not passwords).

Navidrome also accepts reverse-proxy authentication (a user header from
a whitelisted proxy). Failed logins are rate-limited per IP and user.

# Errors

Failures come with **HTTP 200** and `{"subsonic-response": {"status":
"failed", "error": {"code": …, "message": …}}}`[^nd-api], except "too
many transcodes" (HTTP 429). Codes[^nd-resp]: 0 generic, 10 missing
parameter, 40 wrong user or password, 41 token auth not supported, 43
multiple auth mechanisms, 44 invalid API key, 50 not authorised, 70 not
found. Nauta treats 40, 41 and 44 as "signed out".

# Calls used

| Call | Parameters | Answer key |
|---|---|---|
| `getOpenSubsonicExtensions` | – | `openSubsonicExtensions` |
| `ping` | – | – |
| `getUser` | `username` (only the signed-in user's own, error 50 otherwise) | `user` |
| `getAlbumList2` | `type` (newest, …), `size`, `offset` | `albumList2.album[]` |
| `getArtists` | – | `artists` with `ignoredArticles`, `index[].artist[]` ([order](#order)) |
| `getArtist` | `id` | `artist` with `album[]` |
| `getAlbum` | `id` | `album` with `song[]` |
| `getPlaylists`, `getPlaylist` | `id` | `playlists.playlist[]`, `playlist` with `entry[]` |
| `search3` | `query`, `artistCount`, `albumCount`, `songCount` | `searchResult3` with `artist`, `album`, `song` |
| `getCoverArt` | `id`, `size` | image bytes |
| `stream` | `id`, `maxBitRate` (kbit/s), `format` | audio bytes |
| `download` | `id` (a song; an album, artist or playlist id sends a ZIP, not used), `format` (`raw` or a target format), `bitrate` (kbit/s) | the file, or error 50 |
| `scrobble` | `id` (repeatable), `time` (ms, one per `id`), `submission`, `position` | – |
| `star`, `unstar` | `id`, `albumId`, `artistId` (each repeatable) | – |
| `getStarred2` | – | `starred2` with `artist`, `album`, `song` |
| `createPlaylist` | `name` or `playlistId` (replaces the songs), `songId` (repeatable) | `playlist` with `entry[]` |
| `updatePlaylist` | `playlistId`, `name`, `songIdToAdd`, `songIndexToRemove` (0-based; repeatable) | – |
| `deletePlaylist` | `id` | – |
| `getSimilarSongs2` | `id` (song, album or artist), `count` | `similarSongs2.song[]` |
| `getTopSongs` | `artist` (name), `count` | `topSongs.song[]` |
| `getArtistInfo2` | `id`, `count` | `artistInfo2` with `similarArtist[]` |
| `getScanStatus` | – | `scanStatus` with `scanning`, `lastScan` (time), `count` |
| `startScan` | `fullScan`, `target` (neither used); admins only, error 50 for others | `scanStatus` |
| `getLyricsBySongId` | `id` | `lyricsList.structuredLyrics[]` with `synced`, `offset`, `line[]` (`start` ms, `value`) |

`getAlbumList2` types: newest, recent, frequent, random,
alphabeticalByName, alphabeticalByArtist, starred, highest, byGenre,
byYear; `size` is at most 500 (`min(size, 500)` in album_lists.go at
`c18b046`), and an album's `musicBrainzId` is its MusicBrainz album id
(helpers.go, `buildAlbumID3`); the merge of local music reads the whole
list with them ([local music](local-music.md#in-the-servers-pages)). Liked items carry `starred` (a time); playlists carry
OpenSubsonic `readonly` (smart playlists, others' playlists). Similar
songs, top songs and similar artists come from an agent (Last.fm and
others) and are empty without one ([library features](library.md)).

JSON field names (struct tags)[^nd-resp]: songs (`Child`) have `id`,
`title`, `album`, `artist`, `track`, `discNumber`, `year`,
`coverArt`, `duration` (s), `albumId`, `artistId`, `suffix`,
`bitRate`; albums (`AlbumID3`) `id`, `name`, `artist`,
`artistId`, `coverArt`, `songCount`, `duration`, `year` (the original
year where known), `originalReleaseDate` and `releaseDate` (`{year, month,
day}`, `{}` when unknown), `created`; artists `id`, `name`, `coverArt`, `albumCount`.

Play counts ([smart downloads](smart-downloads.md)), read from `main` at
`c18b046`[^nd-resp]: every song (`Child`) and album carries
`playCount` (the signed-in user's plays, left out when 0) and
OpenSubsonic `played` (time of the last play). `getAlbumList2`
`type=frequent` lists albums by play count, `type=recent` by the time
they were last played[^nd-lists].

Scans ([uploads](uploads.md#after-the-upload)), read from `main` at
`759695a` (2026-12-22; `server/subsonic/library_scanning.go`, `api.go`,
`scanner/watcher.go`, `scanner/controller.go`): any user may ask
`getScanStatus`; `lastScan` is the end of the latest scan of any library,
also of one that read only changed folders; `startScan` answers once the
scan runs (or after 3 seconds). The folder watcher runs without being
asked and scans 5 seconds after the last change; dot files don't trigger it.

`stream` serves files with Go's `http.ServeContent`[^nd-stream], so
`Range` works (for POST too); transcoded streams answer
`Accept-Ranges: none`.

`download` ([offline listening](offline.md))[^nd-download], read from
`main` at `c18b046` (2026-12-02; the commit `c9567f9` named in #53 can't
be fetched by its short hash): for a song it answers like `stream` with
`Content-Disposition: attachment`; with `format=raw` (also the default
unless the server sets `AutoTranscodeDownload`) it is the original file,
with another `format` and `bitrate` a conversion; an explicit `format`
wins over a player's forced transcoding. Where `EnableDownloads` is off
it answers error 50 "downloads are disabled" (HTTP 200, JSON). Album,
artist and playlist ids send a ZIP; Nauta downloads per song, so a
broken download costs one song. The download quality presets ask
`format=opus&bitrate=<kbit/s>` and read the answer's `Content-Type`
(`ogg` or `opus`) to know whether the server has an Opus transcoding;
otherwise `format=mp3` ([offline listening](offline.md#download-settings-55)).
Read from the source at `6f1a644`[^nd-lists]: Navidrome server/subsonic/album_lists.go (getAlbumList2) at c18b046
[^nd-convert]: a format the server
can't convert to falls back to its `DefaultDownsamplingFormat`, then to
the original file; the `Content-Type` is the MIME type of the format sent
(`.opus` is `audio/ogg`), and an original already in the asked format is
sent as it is. Not tried against a real server. `scrobble` takes a `time` (ms since the
epoch) per id, which the [outbox](outbox.md) uses for plays made
offline: several `id` with one `time` each in one call, and a different
number of them is error 0 (read from `media_annotation.go` at `c18b046`).
For a submission Navidrome logs a failure and still answers `ok`.

# Order

How Navidrome sorts artists and albums, read from `main` at `d1e7ece`
(2026-12-22)[^nd-order]; `nauta/server_order.py` does the same for the
[local music](local-music.md#in-the-servers-pages) put between them. Not
tried against a real server.

- **The name sorted by** (`order_artist_name`, `order_album_name`): accents
  off a fixed list of letters (ä is a, but č stays), the first article of
  `IgnoredArticles` the name starts with left out (with its case and a space
  after it: "The Band", not "the band"), lower case, typographic quotes and
  dashes as ASCII. Album names lose their article too. The default is
  "The El La Los Las Le Les Os As O A"; `getArtists` sends the setting as
  `ignoredArticles`.
- **`sortName`** of artists and albums (OpenSubsonic; not sent to
  `LegacyClients`, by default DSub) is that name; with `PreferSortTags` (off
  by default) the file's sort tag as written, where there is one. The server
  sorts by the same value, without the case of A–Z.
- **`getArtists`** has the album artists by that name in groups, the groups
  by their id: `#` (digits, signs, other scripts and letters not on the
  list), A to W, X-Z, `[Unknown]` (names starting with "[").
- **`alphabeticalByArtist`**: albums that are no compilation
  (`isCompilation`) first, then by the first album artist's name and the
  album's name. **`alphabeticalByName`**: by the album's name, then the
  artist's. Neither has groups.
- **Other servers** may sort otherwise: gonic (read at `471e6f0`)[^gonic-order]
  sends neither `sortName` nor `ignoredArticles`, sorts artists by the name
  alone ("[" before A, other scripts after Z) and albums by the artist's
  name, compilations among them though it sends `isCompilation`. The groups
  and the place of compilations are used only where the answer's `type` is
  `navidrome`.
- `EnableNaturalSorting` (off by default; "2" before "10") and own
  `IndexGroups` change this order, and no answer says so.

[^nd-api]: Navidrome server/subsonic/api.go
[^nd-mw]: Navidrome server/subsonic/middlewares.go
[^nd-os]: Navidrome server/subsonic/opensubsonic.go
[^nd-resp]: Navidrome server/subsonic/responses
[^nd-stream]: Navidrome core/stream/media_streamer.go
[^nd-download]: Navidrome server/subsonic/stream.go (Download) at c18b046
[^nd-convert]: Navidrome core/stream/legacy_client.go (ResolveRequest) at 6f1a644
[^nd-order]: Navidrome persistence/artist_repository.go (GetIndex) and the files named with it in the sources, at d1e7ece
[^gonic-order]: gonic server/ctrlsubsonic/handlers_by_tags.go (ServeGetArtists, ServeGetAlbumListTwo) at 471e6f0
