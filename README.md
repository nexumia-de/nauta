# Jukebox (Nauta)

*Jukebox* is the name you see in the app grid; the code name *Nauta*
is used for the repository, app id and package. It is Latin for
*sailor*, a nod to Navidrome.

Adaptive GTK4/libadwaita music client for
[Navidrome](https://www.navidrome.org/) and other OpenSubsonic servers
on [Phosh](https://phosh.mobi/) phones and the desktop: albums, artists,
playlists and search, a play queue, and a player bar that stays at the
bottom while you browse.

- **Home and away**: on your home Wi-Fi Nauta talks to the server's
  local address; everywhere else it uses the public one.
- **Client certificates**: servers behind mutual TLS work with a
  PKCS #12 (`.p12`) or PEM certificate.
- **Password stays private**: kept in the keyring, sent only in request
  bodies, never in a URL.
- **Phone-friendly streaming**: separate quality limits at home and
  away; the server converts above them.
- **Like Spotify, on your own server**: a menu on every song (play
  next, add to queue, like, add to playlist, radio), swipe to queue,
  Liked Songs, playlist editing, an editable queue with shuffle, repeat
  and a sleep timer that survives restarts, popular songs and similar
  artists, synced lyrics and volume normalisation. See
  [docs/library.md](docs/library.md).
- **Your own files, with or without a server**: songs in the phone's
  Music folder and folders you add join the library; without a server
  account Nauta plays just those. See
  [docs/local-music.md](docs/local-music.md). They can be copied to the
  server's music folder ([docs/uploads.md](docs/uploads.md)).
- **Find new music** (optional): search YouTube Music for songs,
  albums or playlists and add single songs or whole albums to
  your library through your own
  [MeTube](https://github.com/alexta69/metube) server, set up to save
  audio into Navidrome's music folder. MeTube is reached like Navidrome
  (home/remote, client certificate, proxy login). Album and playlist
  search asks YouTube Music directly from the phone. See
  [docs/downloads.md](docs/downloads.md).

Status: in daily use on a Phosh phone against a real Navidrome
(background playback, lock-screen controls, home and mobile data). See
the [milestones](https://github.com/nexumia-de/nauta/milestones) and
[docs/roadmap.md](docs/roadmap.md).

Nauta is an independent project and not affiliated with the Navidrome
project.

## Install

After the first release, on the phone open <https://flatpak.nexumia.de/>
and tap Nauta; GNOME Software installs it and keeps it updated.
*Jukebox (Nightly)* follows every push to `main`. See
[docs/release-channels.md](docs/release-channels.md).

## Support

Nauta is free for everyone. If you want to support its development
and more free apps, you can do so on
[Liberapay](https://liberapay.com/suitably). What the money pays for
and which fees each platform takes:
[support](https://github.com/nexumia-de/phosh-toolkit/blob/main/docs/support.md).

## Development

This repository uses
[phosh-toolkit](https://github.com/nexumia-de/phosh-toolkit), checked out
next to it; its shared Python package `phosh_toolkit` is part of the app:

```
workspace/
  phosh-toolkit/
  nauta/
```

```sh
[ -d phosh-toolkit ] || git clone https://github.com/nexumia-de/phosh-toolkit.git
bash phosh-toolkit/setup.sh
```

Run with `PYTHONPATH=../phosh-toolkit/lib python3 -m nauta` (or with the
demo library: add `NAUTA_DEMO=$PWD/tests/data/demo`), test with
`scripts/check.sh`, the command CI runs. Details:
[docs/dev-environment.md](docs/dev-environment.md#check).

Agent rules: [AGENTS.md](AGENTS.md). Knowledge bundle:
[docs/index.md](docs/index.md).

## License

GNU Affero General Public License v3.0 or later
(`AGPL-3.0-or-later`), see [LICENSE](LICENSE). Why:
[license decision](docs/decisions/license.md). Contributions are
accepted only under the terms in [CONTRIBUTING.md](CONTRIBUTING.md).
