---
type: Playbook
title: Development environment
description: Hosts the cloud environment needs, host packages, and how to run, test, screenshot and build Nauta.
tags: [development, environment, hosts, testing]
generated: { by: claude-code/2.1.317, at: 2026-11-04T14:00:00Z }
---

# Hosts

Unreachable from the cloud environment on 2026-11-04 (proxy `403`):

| Host | Needed for |
|---|---|
| `www.navidrome.org` | Navidrome documentation |
| `opensubsonic.netlify.app` | OpenSubsonic API specification |
| `demo.navidrome.org` | Navidrome's public demo server, to check the client against a real server |
| `www.subsonic.org` | Original Subsonic API reference |

`musicbrainz.org` and `coverartarchive.org` are needed for the artist
discography ([discography](discography.md)); tests use a stand-in.

`music.youtube.com` and `www.youtube.com` were allowed by the owner on
2026-11-04 and answer. But YouTube Music **does not serve its licensed
catalogue to the cloud container**. Song and album searches answer "No
results", even with `gl: DE` and a visitor id. Album pages come back
empty, and an artist page lists no albums. Only videos, artists,
podcasts, profiles and community playlists come through. So album search
and album resolution can only be checked on the phone (#22).
On 2026-12-07 (review of #104) the catalogue came through: song, album
and playlist searches answered with results, with `hl` `en` and `de`.

Workaround used: Navidrome's source is cloned with git
(`github.com/navidrome/navidrome`), which works. `dl.flathub.org`
answered on 2026-11-04, so the Flatpak can be built locally.

# Host packages (Ubuntu 24.04)

`scripts/check.sh` installs what the app and its tests need (the list
`packages` in it). `bash ../phosh-toolkit/setup.sh` adds the screenshot
and build tools.

The cloud image's default `python3` (3.13) has no `gi`; use
`/usr/bin/python3.12`.

# Check

```sh
scripts/check.sh
```

The `test` job's command, to run before every push: installs missing
packages, fetches phosh-toolkit at the commit the manifest pins into
`.phosh-toolkit/`, validates the metadata and runs all tests, the sync
service's (`server/tests`) included, in a session of their own
(the pinned toolkit's `scripts/test-session.sh`: session bus, virtual
display and an empty private `XDG_RUNTIME_DIR`), so it can also run
inside a real desktop or Phosh session.
Arguments go to pytest (`scripts/check.sh tests/test_ui.py -k header`).
The whole run took six minutes in a cloud session (2026-12-23). Runs
with different test files can go side by side. Never start the tests
with `dbus-run-session` alone inside a real session: it keeps the real
runtime directory, and the user's document portal may be unmounted
([why](../../phosh-toolkit/docs/check-command.md#the-session-of-the-tests)).

# Tests in the shipped runtime

The check above runs on Ubuntu's GTK 4.14, libadwaita 1.5 and Python 3.12;
the Flatpak ships GTK 4.24, libadwaita 1.10 and Python 3.14. The workflow
`flatpak.yml` therefore runs the same tests once more inside the built app,
on x86_64 and aarch64 (`runtime-tests: require`); a failure fails *Flatpak
OK*. Here, after a build of the same manifest:

```sh
flatpak-builder --user --install --force-clean build-dir de.nexumia.Nauta.yml
../phosh-toolkit/scripts/test-in-runtime.sh de.nexumia.Nauta tests/test_ui.py
```

Code and tests come from the checkout, so a change needs no new build
unless it touches the manifest. `xdotool` is missing there, so the swipe
with a real pointer is skipped, and the toolkit's WebDAV stand-in comes
from `PHOSH_TOOLKIT_TESTS`. Details:
[tests in the shipped runtime](../../phosh-toolkit/docs/runtime-tests.md).

# Run, test, screenshot

```sh
export PYTHONPATH=$PWD/../phosh-toolkit/lib                     # shared package
NAUTA_DEMO=$PWD/tests/data/demo /usr/bin/python3.12 -m nauta     # demo library
/usr/bin/python3.12 -m nauta                                      # real server
../phosh-toolkit/scripts/test-session.sh /usr/bin/python3.12 -m pytest    # tests against the sibling toolkit
../phosh-toolkit/scripts/screenshot.sh -i de.nexumia.Nauta -e NAUTA_DEMO=$PWD/tests/data/demo -e PYTHONPATH=$PYTHONPATH -o shot.png -- /usr/bin/python3.12 -m nauta
```

A plain pytest run takes the shared package from the sibling checkout
`../phosh-toolkit`, to try a toolkit change before it is released; only
[`scripts/check.sh`](#check) uses the pinned commit. A test that runs
longer than 120 s prints the stack of every thread
(`faulthandler_timeout` in `pyproject.toml`), also when it hangs outside
`run_until`.

A crash (segmentation fault) prints the stack of the thread that
crashed, not of all: Python stops after 100 threads, newest first, and a
whole run has more, so the main thread was missing (`pytest_configure`
in `tests/conftest.py`, #253). For GTK's side of it run the test under
`gdb -batch -ex run -ex bt --args`.

`NAUTA_DEBUG=1` logs the route, proxy requests and playback.
`NAUTA_KEYRING=memory` keeps secrets in memory (tests, screenshots).
Screenshots of other states: `-a "app.show-view(1)"` (Artists),
`-a "app.search-for('harbour')"` (Search),
`-a "app.show-album('<id>')"`, `-a "app.play-album('<id>')"`; devices
and listening together: `-a "app.play-album('<id>')" -a "app.play-on('Legion Go')"`
or `-a "app.listen-together"`, then `-a app.devices` ([devices](connect.md#demo)).
The sync service alone: `PYTHONPATH=server python3 -m nauta_sync`; its
tests are part of the pytest run (`server/tests`).

# UI tests and animations

The UI tests switch GTK's animations off (`tests/conftest.py`). On CI's
xvfb with software rendering, an animated spinner (a loading page)
redraws so slowly that GTK's frame source is always ready; it outranks
the idle callbacks through which `phosh_toolkit.tasks` delivers worker
results, so a dialog stayed on its spinner for 30 s (found 2026-11-04,
measured as a main context busy in 200 of 200 iterations; locally 12–72
of 300). Whether a slow phone can show the same delay is not known.
