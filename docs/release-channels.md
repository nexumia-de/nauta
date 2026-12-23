---
type: Playbook
title: Release channels
description: Nauta (stable, from tags v<version>) and Nauta (Nightly) (de.nexumia.Nauta.Devel, from every push to main), automated releases with changelog fragments, and store screenshots from the demo library.
tags: [release, nightly, flatpak, ci, changelog, screenshots]
generated: { by: claude-code/2.1.317, at: 2026-11-04T14:00:00Z }
---

# Channels

| Channel | App | App id | Fed by |
|---|---|---|---|
| Stable | Nauta | `de.nexumia.Nauta` | tags `v0.1.0`, … |
| Nightly | Nauta (Nightly) | `de.nexumia.Nauta.Devel` | every push to `main` |

Both come from the shared repository `https://flatpak.nexumia.de/` once
`nexumia-de/nauta` is listed in phosh-apps' `apps.txt` (after the
first tag). Mechanics: the toolkit's
[Flatpak workflow](../../phosh-toolkit/docs/flatpak-workflow.md#release-channels)
and [releases](../../phosh-toolkit/docs/releases.md).

# Nightly variant

`-Dprofile=development` gives the app id `de.nexumia.Nauta.Devel`
(`nauta/config.py`, generated) and derives desktop file and metainfo
from `data/` with `sed` in `meson.build`; `-Dbuild_label` shows the
commit in the About dialog. The window gets the striped `devel` header
bar.

# Release

Every pull request users notice adds a fragment to `changelog.d/`;
the weekly release pull request writes them into the metainfo. The
first release, 0.1.0, is in the metainfo already: push the tag
`v0.1.0` after merging the first pull request, then add the repository
to phosh-apps.

# What's New in the app

phosh-toolkit's [`whats_new`](../../phosh-toolkit/docs/shared-connection.md#after-an-update-whats_new)
reads the metainfo: on the first start after an update that brought a
feature a toast says "Updated to 0.8" with the button What's New; the
menu entry **What's New** (`app.whats-new`) opens the notes of the missed
releases, else of the last five. The last version is kept in
`whats-new.json` in the app's data directory. About shows the notes of
the newest release (`release_notes.add_to`). A start by a
[join link](connect.md#the-join-link) shows no toast, which would delay
the link's own message; the next start without a link does. The demo (`NAUTA_DEMO`) shows
no toast and stores nothing, so the screenshots stay as they are. Tests:
`tests/test_whats_new.py`.

An entry of a fragment has at most 120 characters; the *Changelog* check
fails a pull request whose own fragments are longer.

# Screenshots

`release.toml` lists them; CI takes each at 360×720 and 1000×700,
light and dark, from the built Flatpak with `NAUTA_DEMO` pointing at
`tests/data/demo`: the app starts `nauta/demo.py` on 127.0.0.1 and is
signed in to it, with nothing stored. The demo server draws the covers
(gradients) and plays sine tones, so the repository holds no images or
audio. No network is used.

| Shot | State | Actions |
|---|---|---|
| `albums` | Albums | – |
| `album` | An album | `app.show-album('<id>')` |
| `now-playing` | Now Playing with the queue | `app.play-album('<id>')` |
| `local-music` | An album from the demo's music folder | `app.show-album('local-al:<hash>')` |

The demo library (`tests/data/demo/library.json`, invented names, CC0)
was generated once with a script in the first pull request's session;
edit it by hand. The demo's music folder is written at start from
`tests/data/demo/local.json` ([local music](local-music.md#demo-folder)).
