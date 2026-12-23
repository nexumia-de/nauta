---
type: Concept
title: Play on another device and listen together
description: The sync service (server/nauta_sync) and its protocol, how a device signs in, groups and their state, the clock and drift, the client's link, follower and Devices dialog, the join link and its QR code, setting it up, running the container, and the demo devices.
tags: [sync, connect, listen-together, websocket, playback, server]
resource: ../nauta/sync/
generated: { by: claude-code/2.1.337, at: 2026-12-23T17:00:00Z }
sources:
  - id: decision
    title: Decision record "Play on another device and listen together"
    resource: decisions/connect-and-listen-together.md
  - id: nd-users
    title: Navidrome server/subsonic/users.go (GetUsers) at 7c1e68a
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/users.go
  - id: soup
    title: libsoup 3 SoupWebsocketConnection (max-incoming-payload-size, keepalive-interval)
    resource: https://libsoup.gnome.org/libsoup-3.0/class.WebsocketConnection.html
---

Why it is built this way: [decision](decisions/connect-and-listen-together.md)[^decision].
Issue: nexumia-de/nauta#86.

# For the user

- **Play on another device**: the speaker button in the player bar and on
  Now Playing (or main menu → Devices and Listening Together) lists this
  device and the other Jukebox devices of the same account that are
  online. Picking one
  hands the queue, the song and the position over; this device stops
  and becomes the remote: play and pause, next and previous, seeking,
  the queue (add, remove, move) and the volume there. "This device"
  takes playback back. A device that plays on its own can be picked from
  a device with nothing to play: it goes on and gets a remote.
- **Listen together**: Start a Session makes the queue a shared one and
  shows a six-character code and a QR code. Others on the same music
  server scan it with the phone's camera app ([the join link](#the-join-link))
  or type the code under Join with Code; the host lets them in. Everyone
  hears the same song at the same place on their own device; everyone can
  play, pause, skip and add songs (playing an album as a guest adds it); only the
  host removes or moves songs and ends the session. Leaving goes on with
  one's own queue as it was before joining.
- The player bar and Now Playing say where music plays: "Playing on Legion Go",
  "Listening together · 3".
- Preferences → Devices: the device name (default: the host name) and the
  sync service's address. Without a sync service nothing changes.

# The service

`server/nauta_sync`, Python standard library only (no dependencies),
run as a container (`server/Dockerfile`, `server/compose.example.yml`).
Its jobs, one per file:

| File | Job |
|---|---|
| `service.py` | HTTP: `GET /health` (`{"status": "ok", "version"}`), `GET /ws` upgraded to a WebSocket, the sign-in ("hello") |
| `websocket.py` | RFC 6455 framing: text frames, ping/pong, close; messages up to 4 MiB |
| `navidrome.py` | who a device is: its credentials in a `POST` `getUsers` body to Navidrome |
| `tokens.py` | session tokens for reconnects, 12 hours, in memory |
| `hub.py` | devices per user, connections, group views, messages |
| `connect.py` | hand over, take back, remote of a device that plays alone |
| `together.py` | sessions, join codes, requests, leave, end |
| `groups.py` | a group, its members and roles |
| `state.py` | the group state and the commands on it |

## Signing in

The first message must be `hello` within 15 seconds:

```json
{"type": "hello", "device": {"id": "…", "name": "Legion Go"},
 "auth": {"u": "robin", "t": "…", "s": "…", "v": "…", "c": "…", "f": "json"}}
```

`auth` is what `Subsonic.credentials()` makes for any request (or
`{"apiKey": …}`); it is in the message body, never in the URL. The
service sends it to Navidrome's `getUsers`, which answers only with the
signed-in user[^nd-users], so the user name is Navidrome's, not the
device's claim. Then `welcome` with a `token`; a reconnect sends
`"token"` instead of `auth`. The app drops the token at sign-out (the
next user signs in with their own credentials) and never sends it to
another address than the one that issued it. Errors: `auth` (refused), `server`
(Navidrome not reachable), `hello`.

## Messages

Device → service: `ping {id, sent}`, `status {playing, title, volume}`,
`rename {name}`, `transfer {to, state}`, `control {to}`,
`adopt {for, state}`, `command {action, …}`, `volume {to, value}`,
`start {state}`, `join {code}`, `answer {request, accept}`, `leave`,
`end`, `unavailable {song}`. `adopt` with `state: null` says that the
device plays music it can't share; the remote gets `error` `only-there`.

Service → device: `welcome`, `pong {id, sent, server}`,
`devices {devices}` (the user's online devices with their status and
group), `group {group, role, host}`, `left {reason, state}`,
`share {for}` (a remote wants to control this device: answer with
`adopt`), `volume {value}`, `request {request, name, user}` (to the host),
`waiting`, `refused`, `error {code, message}`.

`left` reasons: `moved` (playback went to another device: stop),
`alone` (the only one left: go on with `state`), `gone` (the player went
away for good: a remote goes on paused), `left`, `ended`. The device
itself uses `offline` when its link is lost, and `lost` when it is back and the
service has not kept its place: a guest gets the own queue back.

## The state

`{queue, index, position, playing, at, rev}`: the position counts from
server time `at`; while playing, the place now is
`position + (now - at)`. Commands (`state.py`): `play`, `pause`,
`seek {position}`, `jump {index}`, `next`, `previous` (restarts after
3 s), `ended {index}` (moves on once per index, however many devices
report it), `add {songs, next}`, `replace {songs, index}`,
`remove {index}`, `move {index, to}`, `clear_upcoming`. Starts and seeks
get `at = now + 0.4 s`.

Queue entries keep only `id`, `title`, `artist`, `artistId`, `album`,
`albumId`, `coverArt`, `duration`, `track`, `year`
(`state.clean_songs`, used by the client too): no file paths, no URLs,
no credentials. Up to 2000 songs; from a longer queue the app sends the
current song and what follows, then as much before it as fits. Songs
that are only on this device (`local:` ids, [local music](local-music.md))
are left out with a toast, since no other device can play them; a
current song that is only here gives way to the next one.

## Groups

- **Connect** (one user): one player, the other members remotes. When
  the player is gone for 30 s (`GRACE`) the remotes get the state,
  paused. A group with one member left ends (`alone`).
- **Together**: a host and players of any user of the server. Codes are
  six characters without 0, O, 1 and I; five wrong codes per user in
  ten minutes (not per device: a device picks its own id), then
  `too-many`. The host's answer lets a device in.
  `remove`, `move`, `clear_upcoming` and `replace` are the host's.
- A device is in one group at most. A device that reconnects within 30
  seconds keeps its place; each drop gets its own 30 s.
- A device that sends nothing for 60 seconds (`IDLE_TIMEOUT`; the app
  pings every 15 s) counts as gone: a phone that loses its network says
  no goodbye.
- Asking to join again replaces the first question to the host.
- A message the hub can't read (wrong types) gets `error` `message`;
  the connection stays. Positions must be finite numbers.

# Time

The client pings five times at the start (every 0.5 s), then every 15 s;
each pong gives `offset = server + trip/2 - received`, and the sample
with the shortest round trip of the last eight counts
(`nauta/sync/clock.py`). The follower checks every 0.5 s: drift above
80 ms is corrected by a seek, at most every 3 s. A device that is
already playing the song when it joins a group keeps playing and is
corrected; a device that loads the song waits, paused, for `at`, and
seeks to the group's place once its stream is ready (a seek before that
is lost, and a slow stream would play from the start until the next
correction). A command (another `at`) is followed at once, without the
3 s pause.

# The client

| File | Job |
|---|---|
| `nauta/sync/link.py` | `Link`: the route (strict local, the music server's home networks), the WebSocket, sign-in, reconnects (2 s up to 60 s), pings, signals |
| `nauta/sync/socket.py` | the libsoup WebSocket with the music server's certificate, proxy cookies and HTTP Basic proxy login (remote address only: the local one is reached without the proxy, often over plain HTTP); up to 4 MiB per message, libsoup keep-alive pings every 20 s[^soup] |
| `nauta/sync/clock.py` | the clock offset |
| `nauta/sync/follower.py` | `Follower`: while in a group it is `Player.remote`; the player's controls become commands, the state is played or shown |
| `nauta/sync/devices.py` | the Devices dialog |
| `nauta/sync/join_link.py` | the join link: made from a code, the code read from it |
| `nauta/sync/join.py` | opening a join link: the question, waiting for the service |
| `nauta/qr.py`, `nauta/qr_view.py` | the QR code: encoder, widget |
| `nauta/sync/preferences.py` | Preferences → Devices |
| `nauta/sync/attach.py` | the window's part: toasts, the host's "Let In?" |

The link follows the music server: it connects after sign-in, closes on
sign-out and in Offline Mode. `sync.json` keeps the addresses, the
device id and its name; nothing secret. The proxy login is the music
server's HTTP Basic user (Pangolin's header authentication counts for
all resources of a policy); a proxy's SSO cookie for the sync service's
own host is not asked for: use header authentication.

`Player` asks `remote.handle(name, …)` before each control while
`remote` is set, takes `playing` and `position` from it while another
device plays, and reports the end of a song with `remote.ended(index)`
instead of moving on. `Player.set_volume()` sets the pipeline's own
volume (the system volume stays the user's). A device that a remote
turned down keeps that volume when it plays alone again; the Devices
dialog then has the slider for this device.

Shuffle and repeat don't work in a group (a toast says so); repeat is
back when the device plays alone. Clear Next Up offers Undo to whoever
may clear. MPRIS Stop pauses the group. In a listening session a guest's
own queue is `Player.set_aside`: `queue.json` keeps that one, not the
session's, so it is there after a restart too.

The handshake follows no redirect: a proxy's login page on another host
would get the client certificate, the cookies and the proxy login.

It also keeps its TLS session from later connections
(`session-resumption-enabled` off at `TLS_HANDSHAKING`). glib-networking
stores session tickets for the whole process, so with the sync service
and the music server on the same host and port, requests were still
accepted with a certificate that had been removed (#212,
[shared connection](../../phosh-toolkit/docs/shared-connection.md#a-changed-client-certificate-http)).
`tests/test_sync_socket.py` pins it.

A device that can't play the current song (offline and not downloaded,
or a stream error) stays quiet, says so once with `unavailable`, and the
member list shows "Can't play this song" until the song changes. It
tries again after a command and when the music server can be reached
again. When no device of the group can play it, the group pauses and the
remotes are told ("Legion Go can't play this song").

# The join link

`nauta://join/<code>`, for example `nauta://join/ABC234`. The `.desktop`
file registers the scheme (`MimeType=x-scheme-handler/nauta;`,
`Exec=nauta %u`); Flatpak exports both lines, so the manifest needs no
permission for it. The nightly app registers it too: with both installed
the desktop decides which one opens. The app gets the link through
`Application.do_open`, running or not.

- **It asks first**: "Join Listening Session?". Any web page can open a
  link, and joining shows the user's name to the host and sets the own
  queue aside. Only Join sends `join {code}`; the host still answers.
- A link that starts the app: after Join it waits up to 30 s (`WAIT`) for
  the sync service, then says why it can't. Signing out drops it.
- Not signed in or in Offline Mode: a toast says so. Without a sync
  service, or in that session already: the Devices dialog.
- A link whose code can't be one (length, letters) is refused in the app
  and does not count as a wrong code at the service.

The QR code has the link in byte mode, level M (25 × 25 modules), dark on
white in the dark style too, 6 px a module with a margin of four.
`qr.py` encodes up to 42 bytes. A link on the sync service
(`https://…/join/…`) was not taken: it sits behind mutual TLS and the
proxy login, which the browser does not have.

# Setting it up

Preferences → Devices → Sync Service Address (and optionally its local
address), Save and Connect: the form asks `/health` at both addresses
first.

# Running the service

```sh
docker run -e NAUTA_SYNC_NAVIDROME=http://navidrome:4533 ghcr.io/nexumia-de/nauta-sync:0.1.0
```

Environment: `NAUTA_SYNC_NAVIDROME` (default `http://navidrome:4533`),
`NAUTA_SYNC_HOST` (`0.0.0.0`), `NAUTA_SYNC_PORT` (`8080`). Put it behind
the same reverse proxy policy as Navidrome; the WebSocket goes over the
HTTPS resource. It keeps nothing on disk: a restart signs every device
in again and ends the groups.

From the source tree: `PYTHONPATH=server python3 -m nauta_sync`; tests:
`python3 -m pytest server/tests`.

The image is built by `.github/workflows/sync-service.yml`: on pull
requests that touch `server/` it is built but not pushed; a tag
`sync-v<version>` pushes `ghcr.io/nexumia-de/nauta-sync:<version>` for
amd64 and arm64. Both run `server/build-image.sh`; only the tag's job
has a token that may write packages.

# Demo

With `NAUTA_DEMO` the app runs the service itself in a thread
(`nauta/demo_sync.py`), signed in against the demo Navidrome, as
"Robin's Phone", with made-up devices: robin's "Legion Go" and "Desktop"
(they take playback over and answer `share`), and "Sam's Phone" and
"Alex's Laptop" of other users, which join any listening session at
once without the host's answer. App actions for screenshots:
`app.devices`, `app.play-on('<device name>')`, `app.listen-together`.

# Checked

- `server/tests`: the state, the hub, the service over real sockets
  (sign-in through a Navidrome stand-in, token, a 50-song queue).
- `tests/test_sync_ui.py`: the window and a second device with its own
  link and real GStreamer playback: hand-over, remote pause, next and
  volume, take back, a remote of a device that plays alone, a session
  with code, request and answer, positions within 0.3 s, a guest's add
  and refused remove, leave with the own queue back, end; the line and the
  Devices button on Now Playing.
- `tests/test_join_ui.py`: the join link in every state above, against the
  real service; `tests/test_qr.py`: the QR code of a link, module by
  module as python-qrcode 8 makes it. By hand on 2026-12-23: 344 random texts
  of 0 to 42 bytes equal python-qrcode's codes, and ZXing read all but the
  empty ones back, and the code from the app's screenshots (light at
  360×720, dark at 1000×700). No camera has read it from a screen, and the
  scheme was not tried from an installed Flatpak.
- Not yet: the owner's phone handing playback to the Legion Go, two
  phones over mobile data, the container behind Pangolin
  ([owner checks](owner-checks.md#play-on-another-device-and-listen-together-86)).
