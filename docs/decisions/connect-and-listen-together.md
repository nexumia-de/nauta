---
type: Decision Record
title: Play on another device and listen together through Nauta's own sync service
description: One server-authoritative state per group in a small WebSocket service next to Navidrome, signed in with the Navidrome account, reached like MeTube; every device streams by itself, starts are scheduled in server time and drift is corrected by a seek.
tags: [decision, sync, connect, listen-together, websocket, navidrome]
generated: { by: claude-code/2.1.337, at: 2026-12-07T12:00:00Z }
sources:
  - id: issue
    title: "nexumia-de/nauta#86, the owner's answers (2026-12-06)"
    resource: https://github.com/nexumia-de/nauta/issues/86
  - id: nd-plugins
    title: Navidrome plugins/host_websocket.go and plugins/capabilities/ at 7c1e68a
    resource: https://github.com/navidrome/navidrome/tree/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/plugins
  - id: nd-jellyfin
    title: Navidrome server/jellyfin/socket.go at 7c1e68a
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/jellyfin/socket.go
  - id: nd-users
    title: Navidrome server/subsonic/users.go (GetUser, GetUsers) at 7c1e68a
    resource: https://github.com/navidrome/navidrome/blob/7c1e68a1e4e68e7257affba4f25cd9cb545c7016/server/subsonic/users.go
---

# Status

Accepted (2026-12-06) by the owner in the issue[^issue], who asked to
answer the open questions by best practice and by how the big players
do it. Recorded and built on 2026-12-07.

# Context

The owner wants Spotify Connect ("play on another device") and Spotify
Jam ("listen together") between Nauta devices. Navidrome has nothing
like it: Jukebox mode plays on the server's own sound card, and
`savePlayQueue` is per user and not live.

How the big players do it[^issue]:

- **Spotify Connect and Jam**: every device keeps a WebSocket to the
  backend, which holds the one state of all devices of the account and
  relays commands, also on the same Wi-Fi. Identity is the account.
- **Jellyfin SyncPlay and remote control**: in the media server, on its
  session WebSocket and user tokens. The server keeps the group state,
  orders commands and says *when* (server time) to play; clients measure
  their clock offset with pings and correct drift by a speed change or a
  seek.
- **Plex Watch Together, Apple SharePlay**: the same shape.

Nobody streams audio between devices; each device fetches the media
itself.

# Decision

## Where the sync service runs

- **Its own small service, in this repository under `server/`**
  (Python, standard library only, image built from `server/Dockerfile`),
  so protocol and client change together. It runs in the media stack on
  the Docker host next to Navidrome, with a health path (`/health`),
  and talks to Navidrome on the Docker network (`http://navidrome:4533`).
- **Reached like MeTube**: its own remote and local address in Nauta,
  behind Pangolin with the same policy as Navidrome (mutual TLS, SSO,
  header authentication). Nauta presents the music server's client
  certificate, proxy login and home networks to it, so the phone needs
  no new secret (a policy's header authentication counts for all its
  resources). WebSocket over the existing HTTPS route; no raw TCP port,
  because Pangolin's TCP resources have neither mutual TLS nor SSO. For
  the same reason Syncplay's own server (line-based JSON over TCP) is not
  used; its and Jellyfin SyncPlay's sync logic are.
- **Not a Navidrome plugin.** At the recorded Navidrome commit
  `7c1e68a` a plugin can open WebSocket connections *to* other servers
  (`host_websocket.go`, with callbacks for their messages) and has
  capabilities for metadata, scrobbling, lyrics, scheduling, task queues
  and lifecycle, but none that serves an HTTP or WebSocket endpoint to
  clients[^nd-plugins]. Navidrome's Jellyfin API has a `/socket`, but it
  only answers keep-alives and has no SyncPlay or remote
  control[^nd-jellyfin].
- The container itself (compose, Pangolin resource, homelab docs) is set
  up on the owner's machine after the service has a release;
  `server/compose.example.yml` shows it.

## How a device signs in

- **Identity is the Navidrome account.** The first WebSocket message
  carries the device's usual `u`, `t`, `s` (or `apiKey`) in its body,
  never in the URL ([form-post credentials](form-post-credentials.md)).
  The service asks Navidrome `getUsers` with them in a `POST` body:
  Navidrome answers only with the signed-in user[^nd-users], so the user
  name comes from Navidrome, also for an API key, and a device can't
  claim another name. The service never sees the password and forgets
  the Subsonic token after the check.
- The service then hands out a random session token (12 hours), kept in
  memory on both sides only, for reconnects.
- Each device has a random id and a name the user can change (default:
  the host name), kept in `sync.json`. Devices of the same user see each
  other; nothing is shared across users unless they listen together.

## Only Nauta

- Rule of three (phosh-toolkit `docs/decisions/code-reuse.md`): only
  Nauta needs it. Ephyra is a Jellyfin client and would use Jellyfin's
  own SyncPlay. The WebSocket is opened with libsoup in Nauta, with the
  certificate, cookies and proxy login of the toolkit's `http.Client`.
- Drift correction needs no toolkit change: the toolkit player already
  seeks and reads the position straight from the pipeline
  (`Media.position_now`, since v0.9.0). The volume of a device is set on
  the pipeline's `volume` property.

## Friends without an account

Out of scope. Spotify Jam, Jellyfin SyncPlay and Plex all need an
account, and a friend here would also need a client certificate and
the proxy login. Version 1: the owner's own devices, and other
Navidrome users of the same server through a join code that the host
confirms. Guest access could be a later issue.

## Sync

- **One state per group, kept by the service**: the queue, the current
  index, the position, play or pause, and the server time `at` from
  which the position counts, plus a revision. Commands are applied by
  the service in the order they arrive and the new state goes to every
  member.
- Queue entries are song ids with the few fields a remote needs to show
  them (title, artist, album, cover id, duration), never stream URLs or
  credentials: every device streams with its own login.
- **Clock offset per device** NTP-style: the device pings, the service
  answers with its time, the sample with the shortest round trip of the
  last eight counts.
- **Starts and seeks are scheduled** 400 ms ahead in server time, so
  every device starts together.
- **Drift**: below 80 ms ignored; above it a seek, at most every three
  seconds. No speed change: it changes the pitch of music.
- **A device that can't play a song** (not downloaded and offline, or
  no access to it) says so; it stays quiet for that song, the others go
  on, and the service shows it in the member list.
- **The end of a song** is reported by each playing device with the
  index it ended; the service moves on once per index, so three devices
  don't skip three songs.

## Groups

- **Play on another device** (Connect): one device plays, the others of
  the same user are remotes. Picking a device hands the queue, song and
  position over; the old one stops and becomes the remote; "This Device"
  takes playback back. When the playing device goes away for longer than
  30 seconds, the remotes get the last state and continue paused.
- **Listen together** (Jam): the host starts a session and gets a
  six-character code. Another user (or device) joins with the code and
  the host confirms. Every member plays; every member can play, pause,
  seek, skip and add songs; only the host removes songs and ends the
  session. Leaving continues with one's own queue as it was before
  joining. Wrong codes are limited to five per user in ten minutes.
- A device is in at most one group.
- Shuffle and repeat are not part of the group state in version 1:
  songs are shuffled before they go to the queue.

# Alternatives

- **Syncplay's server as is**: line-based JSON over raw TCP, which
  Pangolin can't put behind mutual TLS or SSO; made for video files the
  users have already.
- **A Navidrome plugin**: not possible at `7c1e68a` (above).
- **LAN discovery only (mDNS)**: would not work away from home; Spotify
  uses it only for speakers that are not signed in.
- **Audio streamed from one device to the others**: needs the
  phone's upload and battery; every big player lets each device fetch
  the media itself.

# Consequences

- One more container on the homelab and one more address in Nauta
  (Preferences → Devices). Without it Nauta is unchanged.
- Nauta can't scan a QR code, and a camera app only opens links: the code
  is shown as the QR code of a [join link](../connect.md#the-join-link)
  (`nauta://join/<code>`, nexumia-de/nauta#92, 2026-12-23).
- [Devices and listening together](../connect.md) describes the
  protocol and the client.
