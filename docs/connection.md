---
type: Concept
title: Connection, home network, client certificates and the password
description: How Nauta picks the local address on a listed home Wi-Fi and the remote address elsewhere, presents a client certificate, keeps the password in the keyring and sends it only in request bodies.
tags: [connection, network, mtls, tls, keyring, security, subsonic]
resource: ../nauta/connection.py
generated: { by: claude-code/2.1.317, at: 2027-01-01T19:00:00Z }
---

The route, client certificates, connection form, keyring and media
proxy are phosh-toolkit's `phosh_toolkit` package, shared with Ephyra:
[shared connection and playback](../../phosh-toolkit/docs/shared-connection.md).
This file keeps what is Nauta's.

# The owner's setup

One Navidrome server, reachable at home on the LAN and elsewhere through
a public URL behind a reverse proxy that requires a **client
certificate** (mutual TLS). The existing Linux clients can't present
one; that is why Nauta exists.

# Route: strict about the local address

Jellyfin answers who it is without credentials (a server id), so Ephyra
can check that the local address is really its server before sending
the token. The Subsonic API has **no such id**
([Subsonic API](subsonic-api.md)), and every request carries
credentials. A stranger's server at the local address would get the
user name and a salted token, which it could replay.

So Nauta's `Connection` sets `strict_local`: the local address is
tried **only when NetworkManager reports a Wi-Fi from the home list**.
Without a list, without NetworkManager access, or on any other network
Nauta uses the remote address only.

| Situation | Tried in order |
|---|---|
| On a listed home Wi-Fi | local, then remote |
| Other Wi-Fi, mobile data | remote only |
| No home list, or NetworkManager not reachable | remote only |

The probe is `getOpenSubsonicExtensions` (no credentials): the server
must answer as an OpenSubsonic server with the `formPost` extension,
or setup stops with "Jukebox needs an OpenSubsonic server such as
Navidrome".

# Switching while the app runs

When the network changes, the route is chosen again: GLib's network
monitor and NetworkManager's own signals both trigger it, a change
during a running search searches again, and a song that is playing
moves to the new address (the window calls `proxy.follow(connection)`;
GStreamer reconnects with a `Range`; since toolkit v0.12.0 a rerouting
cuts requests still waiting for the server's headers, so the player
asks again at the new address). Before
nexumia-de/phosh-toolkit#34 Nauta could stay on the local address after
leaving the home Wi-Fi (owner's report, 2026-11-04). Details:
[toolkit](../../phosh-toolkit/docs/shared-connection.md#route-route-router).

# Offline Mode

`Account.offline_mode` makes `Connection` (and the MeTube router) quiet
(`quiet.py`): the route is `offline` with the error "Offline Mode is on",
`resolve` and `call` fail at once and the media proxy refuses, so no
request is made ([offline](offline.md#offline-mode-and-the-phone-as-library)).

# Proxy login

Some reverse proxies have their own login in front of Navidrome
(Pangolin's resource authentication, Authelia, Authentik, …). The owner's
proxy sets it for all resources: mutual TLS worked, then the proxy
answered `401 Unauthorized` (2026-11-04). The toolkit detects this and
shows the proxy's login page in a web view
([proxy login](../../phosh-toolkit/docs/shared-connection.md#proxy-login-proxy_login)):

- during setup, from the connection form;
- later, when the proxy's session runs out: the router's `proxy-login`
  signal opens the page from the window (`Window._on_proxy_login`), and
  the app is not signed out of Navidrome.

The proxy's cookies are kept in the keyring (kind `proxy-cookies`) and
loaded by `Connection`; they go only to the server's address, also for
playback through the media proxy.

## Certificate hosts (identity provider on another host)

The web view gives the client certificate only to the server's host and
to the hosts in `certificate_hosts_extra` (toolkit v0.4.0,
nexumia-de/phosh-toolkit#47); any other host that asks gets none and its
request is cancelled. A login whose identity provider is on another host
behind the same mutual TLS (e.g. Pangolin's or Authelia's page on
`auth.example.org` while Navidrome is on `music.example.org`) needs that
host listed (#45):

- setting `certificate_hosts` (list of host names) in `account.json`
  and `downloads.json`;
- edited as "Other Certificate Hosts" in the toolkit's connection form
  (an expander in the server group, shown while a certificate is
  chosen; toolkit v0.5.0, nexumia-de/phosh-toolkit#52/#53, which also
  has `proxy_login.parse_hosts`). `ConnectionForm.apply()` writes
  `account.certificate_hosts`, so the form appears in setup,
  Preferences → Connection and Preferences → New Music without own code;
- passed as `certificate_hosts_extra=` to both `proxy_login.sign_in()`
  calls in `Window` (music server and MeTube). Test
  `test_proxy_login_opens_the_login_page`, `tests/test_connection_form.py`.
- The form passes the hosts to `make_page()` itself, so the first login from
  the setup form gets them too.

## Proxy user name and password instead (HTTP Basic)

A proxy session ends (Pangolin: after 30 days by default), and with it
comes the login page again. Pangolin's **header authentication** (HTTP
Basic per resource) avoids that: the form's "Proxy Login" row takes a
user name and password once, the keyring keeps them (kind
`proxy-credentials`), and every request to the remote address carries
them, streams too
([toolkit](../../phosh-toolkit/docs/shared-connection.md#http-basic-auth-at-the-proxy-proxycredentials),
[decision and security trade-off](../../phosh-toolkit/docs/decisions/proxy-basic-auth.md)).

- Works for Navidrome because the Subsonic credentials are in the body:
  Pangolin passes the `Authorization` header on, and Navidrome's
  Subsonic API does not read it (`server/subsonic`, commit `7c1e68a`).
- Only with Platform SSO **off** and "extended compatibility" on does
  Pangolin answer a missing or wrong header with a Basic challenge; then
  setup expands "Proxy Login" and marks it, and later the window says to
  check it in Preferences → Connection. With SSO on (the owner's setup)
  Pangolin redirects to its login page instead (code read at `9af8dad`,
  `verifySession`): the web view appears, and "Proxy Login" is opened by
  hand. Browsers keep their SSO login either way.
- Owner's side in Pangolin: in the resource policy of Navidrome and
  MeTube, turn on "Basic header authentication" with a user name and
  password made for the phone only (random, from the password manager);
  keep Platform SSO and mTLS on. A policy's header auth counts for all
  its resources; separate pairs per resource need separate policies. In
  Nauta, open "Proxy Login" in the connection form and enter the pair.
  On a lost phone: change it and block the phone's client certificate.

# Sign-in and the password

- Setup checks the addresses and the certificate (toolkit form), then
  the sign-in page asks for user name and password and checks them with
  `ping`.
- The setup page (`setup.py`, #71) shows only what is needed to get in:
  the form's Server group (address, client certificate, proxy login).
  The Home Network group is optional and needs a working remote address,
  so on a first start it is left out; after the sign-in a toast "Add a
  local address?" with Set Up opens Preferences → Connection.
  When the account already has a local address or home networks (back on
  setup after a sign-out), the group is shown, because Connect checks
  that address too; a local address alone is then enough to connect.
  Connect and Sign In sit in the page's bottom bar (above the on-screen
  keyboard); Connect is off until an address is entered. The header bar's menu has Report a Problem… and About, so
  someone stuck on setup can still report it; Preferences need a
  library and are not offered. Below Connect, Use Without a Server opens the
  library of the music folders
  ([local music](local-music.md#without-a-server)). No field has the focus when the page
  opens (GTK would focus the address and open the keyboard).
- Token authentication needs the **password itself** on the client
  (`t = md5(password + salt)`), so it is stored in the keyring
  (libsecret, schema `de.nexumia.Nauta`, attribute `kind` =
  `password`); in the Flatpak through the Secret portal.
- Every request is a `POST` with `u`, `t`, `s` in the form body and
  a fresh salt each time; the password itself never leaves the phone
  ([decision](decisions/form-post-credentials.md)).
- Errors of the setup, Preferences → Connection and the download server
  form are shown in a wrapping line under their group
  (`phosh_toolkit.form_message.FormMessage`, toolkit v0.11.0), not in a
  toast, which is cut off at 360 px and goes away while the person
  retypes (#100). The Sign In page does the same under its group: the
  server's reason, or "Wrong API key", with the password row marked,
  until a field is edited. The forms' `toast` argument is gone.
- An error 40/41/44 signs out: the password (or API key) is forgotten
  and the setup page shows, with a toast.
- The account file `$XDG_CONFIG_HOME/nauta/account.json` holds
  addresses, home networks, user name, how the user signed in (`auth`:
  `password` or `api-key`), server type and version, qualities and
  style; never the password or the key.

## Sign in with an API key (#12)

The sign-in page's switch "Sign In With an API Key" turns the password
row into an "API Key" row. Navidrome makes keys per player under
"Players & API keys" in its web UI; they start with `nds_`
([Subsonic API](subsonic-api.md#authentication)).

- The probe must list the extension `apiKeyAuthentication`, otherwise
  the page says the server doesn't accept API keys.
- Every request then carries only `apiKey` in the form body, never with
  `u`, `t` or `s` (Navidrome answers error 43 to the mix).
- The key does not name its user, so the page still asks for the user
  name (shown in the preferences, used to tell own playlists from
  others'). `getUser` with that name checks it: Navidrome answers only
  for the signed-in user, so a key of another user is refused with
  "This API key belongs to another user".
- The key is kept in the keyring (`kind` = `api-key`) instead of the
  password; signing in either way forgets the other secret. Pasted
  spaces and line breaks around the key are dropped.
- Revoking the key in Navidrome gives error 44 on the next call, which
  signs out like a changed password; the toast names what was refused:
  "API key refused. Sign in again." or "Password refused. Sign in
  again." (#60). Short enough to fit an `AdwToast` at 360 px; the
  longer "The server didn't accept the … Sign in again." was cut to
  "The server didn't accept the API …" on the phone.

# The keyring's prompt

## Saving

A locked keyring answers only after its unlock prompt, and a call on the
main thread freezes the window until then (#242). `RouteLogin`
(`nauta/route_login.py`), shared by `Connection` and `Downloads`, keeps
and reads the certificate and the proxy login:

- `save_form(form, done)` writes the form's secrets in a worker
  (`ConnectionForm.apply(account, done)`, toolkit v0.30.0), reads them
  back there, and only then changes the account, the account file and the
  login in use, all at once. Until then, and after an error, the old
  connection goes on: the account file is written before the account in
  memory changes (`change_account()`), and a file that can't be written
  is an error like any other, so the page does not wait for good. `reconnect()` then looks for the route.
- The page stays `waiting` until `done`, so closing it loses nothing
  ([closed pages](closed-pages.md)). An error is shown in the form, or as
  the window's toast when the page was closed meanwhile.
- Signing in: once the server has accepted the user, the form is saved,
  then the password goes into the keyring, then the account is signed in.
  An app that is killed in between starts on the setup page with the
  address filled in.
- After a dismissed prompt the form can't show the proxy login and its
  cookies. Saving then leaves them in the keyring, unless a new login was
  typed or signed in with (toolkit v0.32.0,
  `tests/test_keyring_dismissed.py`).
- While MeTube's form is being saved, Remove MeTube Server is off: the
  server would be back at the end.

The upload folder on the same page is kept first, its login in a worker as
well ([uploads](uploads.md#how), #243).

## The start (#244)

The window shows at once; `Connection` and `Downloads` read certificate,
proxy login and password in a worker (`RouteLogin.start_login()`), MeTube's
after the music server's, so that two prompts do not show side by side. The
upload folder's login ([uploads](uploads.md#how)) waits for it too, and is
not asked for when the setup page came instead.

- Until the keyring has answered (`starting`), `signed_in` says what the
  account file says, so the library opens, with the route "connecting".
  `resolve()` is held back, and with it every `call()`: no request goes out
  without the password. Downloaded songs play meanwhile, and in Offline
  Mode the phone's library is there as always.
- Then `login-read` is emitted and the route is looked for. Without a
  password in the keyring, or after a dismissed prompt, the setup page
  shows, as before #244: without a toast, and the user name and the saved
  queue are kept for the next sign-in. Who waited for the route gets an
  error.
- The sync service's link waits for `login-read` too. It takes the proxy
  login from the music server's HTTP client and never asks the keyring.
- A form saved or a sign-out during the start wins over its late answer.

While the prompt is open the server's pages stay on "Connecting…" and do
not switch to the phone's library: with an unlocked keyring, the usual
case, that would flash at every start.

## Sign Out and Remove MeTube Server (#244)

Both stop using the secrets at once and call `forget()` of the app's
keyring (`nauta/forgetting.py`): from then on the kinds count as gone for
every reader, and a worker removes them. A `store()` of the next sign-in
or form takes the mark away, so a removal that comes late undoes nothing.
The process ends only after the removal has run.

## What the keyring refuses

A dismissed prompt or a missing keyring daemon refuses: `store()` then
keeps the secret in memory only and the keyring still has the one from
before, and `clear()` leaves the entry (#250). `keyring-leftovers.json` in
the config directory (`nauta/leftovers.py`) names the kinds, never a
secret or anything made from one, whose entry must not be used:

- **A password or API key is used only with the account it was stored
  for.** `sign_in()` notes both kinds (`hold()`) before the first thing
  that belongs to the new account is saved, which is its address, and
  takes the note back (`settle()`) once the account file has the user. If
  the keyring did not take the new password, or the app was killed in
  between, the note stays: the next start shows the setup page instead of
  sending the old password to the new server. If the note can't be
  written, nobody is signed in and nothing has changed. If the account
  can't be saved, both secrets are forgotten.
- **A refused removal is made up for.** The kinds of `forget()`, and of a
  `clear()` that was refused, count as gone after a restart too. They are
  removed right after the keyring gave or took another secret, those of
  the download server along with the music server's: it is unlocked then,
  or does not prompt for a removal, so there is no prompt just for that. The
  setup page already asks for the proxy login, so that is soon.
- **Except a `clear()` of what could not be read.** Nobody asked for the
  removal of a secret the app never saw, so a refused one is not noted and
  the secret is there again at the next start, as before #250. The
  connection form leaves such a proxy login alone by itself since toolkit
  v0.32.0 ([saving](#saving)).
- The entries themselves are stored as released versions do, so theirs go
  on working and an older version can read new ones. An old password that
  a version up to v0.7.2 already left beside a new account can't be
  recognised.
- Someone who dismisses the prompt while signing in signs in again at the
  next start, also with the same account as before.
- The upload folder's login names its address in the entry instead
  ([uploads](uploads.md#the-login-and-its-address), #254).
- Changing the address in the preferences keeps the password: that is the
  same server under another address.

Why not server and user in the entry next to the password: the address
changes without a new sign-in, and older versions would send the whole
entry as the password. Why not a digest in the account file: a password can
be guessed from it.

## Tests

`tests/test_keyring_worker.py` (saving), `tests/test_upload_login.py` (the
upload folder) and `tests/test_keyring_start.py` (the rest), with a keyring
that refuses the main thread and can be held back like a prompt.
`tests/test_keyring_refusals.py`: a stand-in for libsecret whose prompt is
always dismissed.

2027-01-01, by hand with gnome-keyring 46 and its real prompt (Xvfb, no
Flatpak): the secrets v0.7.2 stored open; while the keyring is locked the
window shows, the main loop runs on and nothing is sent before the prompt
is answered; a dismissed prompt leads to the setup page and removes
nothing. Outside a Flatpak a locked keyring keeps the secrets of Sign Out
and Remove MeTube Server (libsecret does not prompt to remove them); the
app no longer reads them. Not tried: the Secret portal, a phone.

2027-01-01, a script over `nauta.keyring` with gnome-keyring 46 (no
Flatpak, no window): a password v0.7.2's code stored is read; forgotten
while the keyring is locked, it stays there, is noted and not read after a
restart; the first start with the keyring unlocked removes entry and note.

# A full disk

What is saved on the way to an answer must not stop the answer (#255): a
file that can't be written is logged, and the rest goes on.

- **The server's version** (`Connection.resolved()`): the connection comes
  up; the new version is used at once and goes into the file with the next
  save. `Downloads.resolved()` saves nothing.
- **A refused password and Sign Out** (`sign_out()`): the setup page shows.
  The file still names the user, but the next start finds no password and
  shows the setup page again.
- **The play queue** (`QueueMemory.save()`), saved before the setup page
  shows at a start without a password, and when the app closes.
- **The sync service's device id** at the first start: another one is made
  at the next.

What the user saves with a button says why it failed instead, and the old
settings go on: the connection forms ([saving](#saving)) and the sync
service's addresses.

What the user switches or removes counts at once in the running app, saved
or not (#259): every setting in the preferences, Offline Mode, the order of
the albums, the filters of Find New Music, Remove MeTube Server, Remove
Sync Service, the device name and the use without a server. A toast says
"Not saved: No space left on device"; the next start has the old setting
unless a later save of the same file worked. A removed MeTube server is
then back without its certificate and login, which are gone for good.

One place does it, `nauta/keeping.py` (`Keeping`, for `Connection`,
`Downloads` and `Link`):

| Method       | The file can't be written | For                                    |
| ------------ | ------------------------- | -------------------------------------- |
| `save()`     | raises `OSError`          | a caller that takes the change back    |
| `keep()`     | signal `not-saved`, False | what the user switched or removed      |
| `try_save()` | logged                    | what nobody has to know, or waits for  |

The window turns `not-saved` into the toast, in the preferences when they
are open (the topmost, Ctrl+, opens them again), as they cover its own; a
new one replaces the last. A new setting calls `keep()`.

The index of the downloads has its own file and its own toast
([offline](offline.md#a-full-disk)), so what follows a setting there goes on too.
`tests/test_full_disk.py`, `tests/test_full_disk_settings.py`; the saves are
made to fail there. Tried by hand with the demo library on a full tmpfs
(2027-01-01), not on a phone.

# Verified (2026-11-04, cloud container)

`tests/test_api.py` and `tests/test_ui.py` against `nauta/demo.py`,
also over real mutual TLS with `openssl`-made certificates: refused
without the certificate, works with PKCS #12; credentials only in the
body with a fresh salt; the strict route at home, away, without
NetworkManager and without a list; a wrong password signs out. Not yet
against a real Navidrome or the owner's proxy (M1).

2026-11-22: `tests/test_api.py` and `tests/test_ui.py` sign in with an
API key against the demo server, which checks keys as Navidrome's
`authenticateAPIKey` does at `7c1e68a` (errors 43, 44; `getUser` error
50): only `apiKey` in the body, the key in the keyring and not in the
settings file, a wrong key, a key of another user, a server without the
extension, switching back to the password. Not yet against the owner's
Navidrome ([owner checks](owner-checks.md#api-key-sign-in-12)).

2026-12-01, on the phone: release 0.4.0 in a hidden headless cage
(360×720, fresh data directories, in-memory keyring) against the
public `demo.navidrome.org` (Navidrome 0.65.0, lists
`apiKeyAuthentication`). A key made for a test player of the `demo`
user signed in with the user name `demo`, and the library showed.
After the key was revoked on the server, the next tap showed the setup
page with the toast "The server didn't accept the password. Sign in
again." – right behaviour, wrong word for a key (issue #60, fixed: the
toast now says "API key refused. Sign in again."). Staying signed in
after a restart needs a persistent keyring and is left to the owner.
