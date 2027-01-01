---
type: Concept
title: Uploads of local songs to the server
description: Songs only on this phone copied into the server's music folder through a WebDAV folder - where Upload to Server is offered, the path on the server, the list, the wait for Navidrome's scan and the hand-over of likes, playlist entries and plays.
tags: [uploads, local-music, webdav, navidrome, library]
resource: ../nauta/uploads.py
generated: { by: claude-code/2.1.332, at: 2026-12-23T01:20:00Z }
sources:
  - id: nauta-118
    resource: https://github.com/nexumia-de/nauta/issues/118
    title: Nauta, upload local songs to the server (wanted by the owner on 2026-12-17)
  - id: toolkit-uploads
    resource: ../../phosh-toolkit/docs/uploads.md
    title: phosh-toolkit, Uploads to the media server (engine, WebDAV steps, form, server setup)
  - id: nd-scan
    resource: https://github.com/navidrome/navidrome/blob/759695ae53a36c004b48eb7ba3ddc2b87765c092/server/subsonic/library_scanning.go
    title: Navidrome server/subsonic/library_scanning.go at 759695a (startScan, getScanStatus)
  - id: nd-watcher
    resource: https://github.com/navidrome/navidrome/blob/759695ae53a36c004b48eb7ba3ddc2b87765c092/scanner/watcher.go
    title: Navidrome scanner/watcher.go at 759695a
---

# For the user

- **Set up once**: Preferences → Connection → Uploads: address, user name
  and password of a WebDAV folder on the server, inside Navidrome's music
  folder, and Test Upload Folder. Saved with Save and Reconnect; an empty
  address turns uploads off. How to make the folder on the server (rclone
  or nginx): [the toolkit's page](../../phosh-toolkit/docs/uploads.md#server-setup-for-the-owner).
- **Upload to Server** in the menu of a song, an album, a playlist and Now
  Playing, for the songs only on this phone[^nauta-118]. Among other songs
  the item counts them ("Upload 2 songs to Server"). Without an upload
  folder the toast offers Set Up. Insensitive while offline.
- **Upload All Local-Only Songs** in Preferences → General below the Music
  Folders (the issue named "Library", a page Nauta does not have, see
  [local music](local-music.md)).
- **The list** is the one of the downloads (Preferences → Offline →
  Downloads, also from the Uploads row on General), titled Downloads and
  Uploads while there are uploads: one row per album with its progress,
  Pause, Resume, Try Again with the reason, Cancel with Undo.
- **Networks**: as for downloads: Wi-Fi unless Download Using Mobile Data
  is on, Only at Home, nothing in Offline Mode.
- The local file stays and keeps playing from the phone.

# How

| Module | Job |
|---|---|
| `uploads` | `Uploads`: the toolkit's `Uploader`[^toolkit-uploads] joined to the account; `target()`, `batches()` (state per album) |
| `upload_store` | `Sent`: songs uploaded that the library does not show yet (`uploaded.json`) |
| `upload_scan` | `wait()`: until the server scanned its folder |
| `upload_ui` | the menu item, the toasts, the groups in Preferences |
| `upload_list`, `transfer_row` | the rows in the list, shared with the downloads |

- **Kept** in the account's directory next to the downloads' index:
  `uploads.json` (the toolkit's queue) and `uploaded.json`. The address is
  `Account.upload_url` (new, empty when missing, so older files open
  unchanged), the login a keyring secret of its own. Both stay after Sign
  Out, as the server's address and the proxy login do: signing in to
  another server needs another upload address.
- **The login never blocks the window** (#243): a locked keyring answers
  only after its unlock prompt. `Uploads.configure()` reads the login in a
  worker. At the start nothing is sent until it is there ("Waiting for the
  keyring"); after a change in Preferences the folder before goes on until
  then. Of two folders the newer one counts, and closed uploads ignore the
  answer. Save and Reconnect writes the login in a worker
  (`UploadForm.apply(copy, done)`, on a copy of the account) and changes the
  account only afterwards, so the new address never gets the old login
  ([also after a restart](#the-login-and-its-address)). If
  the login or the account file can't be written, the form says so and the
  uploads go on as before.
- **Which songs**: the menu leaves out songs known to be on the server
  (`LocalMusic.aliases`), queued or sent. Before queueing,
  `Online.absent()` reads the server's album and artist lists again (the
  ones kept for the pages may be 15 minutes old), asks for the albums it
  has a part of (`getAlbum`, one call each) and leaves out what it has
  ("Already on the server"), so a stale page never sends a song twice. In
  Offline Mode nothing is asked or queued. A song that is twice in a
  playlist is queued once; all songs are queued with one write of the
  queue file (`Uploader.add_many()`), and leave it with one
  (`cancel_many()`); so do Pause, Resume and Try Again (`pause_many()`,
  `resume_many()`), which change only the songs of their album. When what stopped
  the uploads is repaired (a new upload folder, the proxy's login, more
  songs to upload), `resume_unpaused()` runs the queue again and leaves
  the paused songs paused. A file of the same
  name and length on the server counts as sent, another file of that name
  is never replaced ("Another file with this name is on the server").
- **Path**: `<Album Artist>/<Album>/<disc>-<track> <Title>.<ext>`, each
  part through `safe_name()`; the file is sent as it is. Without a track
  number the title alone: for a file without tags that is its name, which
  is also the title Navidrome gives it. Navidrome's names for missing tags
  (`[Unknown Album]`, `[Unknown Artist]`) count as Nauta's "Unknown" in the
  [match](local-music.md#what-is-done).

# The login and its address

A keyring whose unlock prompt is dismissed refuses to store: a new login is
then kept in memory until the app quits, and the keyring still has the one
from before. The account file, too, can fail to be written after the login
was stored. So that no login goes to another address (#254), its entry in
the keyring names the address it was stored for, next to user name and
password. The rule is the toolkit's
([the login and its address](../../phosh-toolkit/docs/uploads.md#the-login-and-its-address),
v0.34.0, #265): `Uploads` reads with `Credentials.of(keyring, account)`,
`UploadForm` stores the address with the login. What it means here:

- **A login with another address than the account's is not used**, by the
  uploads or on the page. Uploads then go out without a login, which the
  folder refuses, and the user enters it again. That is also so when only
  the address was changed while a dismissed prompt hid the login.
- **Logins of versions up to v0.7.2** name no address. One is used as long
  as the address stays as it was: the first change of it is noted in the
  account file (`Account.upload_login_named`), and from then on a login
  without an address is not used. It gets its address with the next Save
  and Reconnect. Older versions read the new entries. A wrong pair such a
  version already left behind can't be recognised.
- **On the page** a login of another address counts as one the keyring did
  not give, not as none: a page opened while the one before still saves
  would otherwise remove the new login.
- The unused login stays in the keyring until the next one replaces it or
  uploads are turned off.

Why not a note in `keyring-leftovers.json`, as for the
[password](connection.md#what-the-keyring-refuses): the login is JSON, so
older versions can read it with an address in it, and a read that is late
or runs beside a save is checked too.

# After the upload

1. When nothing more can go out now, `upload_scan.wait()` asks
   `getScanStatus` every 3 seconds. Navidrome's folder watcher is on by
   default and scans 5 seconds after the last change
   (`Scanner.WatcherWait`), 15 seconds later when a scan runs
   then[^nd-watcher]; the hidden `.….part` file is ignored by it.
2. A scan that ran already when the last file arrived does not count, it
   may have passed the folder. When no other begins within 24 seconds
   (watcher off, a network file system), Nauta calls `startScan`, which
   Navidrome allows admins only (error 50)[^nd-scan]. For others the songs
   wait for the server's next scan.
3. After the scan the server's albums and artists are read again. The
   sent songs are looked for with the ones that wait for a
   [hand-over](local-music.md#hand-over) as soon as the lists are there,
   without a page being opened (`Online._read`): likes, playlist entries at
   their place and plays with their time go to the server's song, and the
   song leaves the list.
4. Closed, offline or not found: the songs stay in the list ("waiting for
   the server's scan") and are looked for whenever the lists are read: at
   the next start, after 15 minutes, with Refresh Library.

A song whose tags the server reads otherwise is never matched and stays in
the list until it is removed there; its likes stay on the phone.

# Not in it

- **A selection of several songs**: Nauta's lists have no selection mode;
  it serves the queue and playlists as well: #161. Albums, playlists and Upload All
  cover the rest.

# Tests

`tests/test_uploads.py` (path, states, `uploaded.json`, the wait for the
scan with a stand-in, what the server lacks) and
`tests/test_uploads_ui.py`: the real widgets against the demo server and
the toolkit's WebDAV stand-in (`tests/lib/webdav_server.py` of the
checkout the shared package comes from): an album with a like, a play and
a playlist entry, a song the server has, a user who may not scan, networks,
a read-only folder and Try Again, cancel and Undo, a wrong login repaired in
Preferences, another start. `tests/test_upload_login.py`: saving and the
start with a keyring that refuses the main thread and can be held back
like a prompt. `tests/test_upload_address.py`: which login the stand-in gets
after the keyring or the disk refused something, with a stand-in for
libsecret; not with a real keyring or the Secret portal.

**Not tested**: a real Navidrome with rclone or nginx, a real proxy with a
client certificate, the phone ([owner checks](owner-checks.md#uploads-118)).
The demo server's "scan" adds the album from the files' tags as Nauta read
them, so it does not show whether Navidrome reads them the same way.

[^nauta-118]: https://github.com/nexumia-de/nauta/issues/118
[^toolkit-uploads]: ../../phosh-toolkit/docs/uploads.md
[^nd-scan]: https://github.com/navidrome/navidrome/blob/759695ae53a36c004b48eb7ba3ddc2b87765c092/server/subsonic/library_scanning.go
[^nd-watcher]: https://github.com/navidrome/navidrome/blob/759695ae53a36c004b48eb7ba3ddc2b87765c092/scanner/watcher.go
