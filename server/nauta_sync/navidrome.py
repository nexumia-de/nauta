"""Who a device is: its Subsonic credentials checked with Navidrome
(docs/decisions/connect-and-listen-together.md). getUsers answers with
the signed-in user only (Navidrome server/subsonic/users.go at
7c1e68a), so the user name comes from Navidrome, also for an API key.
The credentials go in a POST body and are not kept."""
import json
import urllib.error
import urllib.request
from urllib.parse import urlencode

from nauta_sync import VERSION

USER_AGENT = f"NautaSync/{VERSION} (+https://github.com/nexumia-de/nauta)"
FIELDS = ("u", "t", "s", "apiKey")
# Subsonic errors that mean "not these credentials".
REFUSED = (40, 41, 43, 44)


class Refused(Exception):
    """Navidrome said no to the credentials."""


class Unreachable(Exception):
    """Navidrome did not answer."""


def user_name(base_url, auth, timeout=10):
    """The Navidrome user the credentials in `auth` belong to."""
    if not isinstance(auth, dict):
        raise Refused("no credentials")
    fields = {k: auth[k] for k in FIELDS if isinstance(auth.get(k), str) and auth[k]}
    if not fields.get("apiKey") and not all(fields.get(k) for k in ("u", "t", "s")):
        raise Refused("no credentials")
    body = urlencode({**fields, "v": "1.16.1", "c": "nauta-sync", "f": "json"}).encode()
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/rest/getUsers", data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            answer = json.loads(response.read())["subsonic-response"]
    except (OSError, ValueError, KeyError) as e:
        raise Unreachable(str(e)) from None
    if answer.get("status") != "ok":
        code = (answer.get("error") or {}).get("code")
        if code in REFUSED:
            raise Refused(f"error {code}")
        raise Unreachable(f"error {code}")
    users = (answer.get("users") or {}).get("user") or []
    name = users[0].get("username") if users and isinstance(users[0], dict) else None
    if not isinstance(name, str) or not name:
        raise Unreachable("no user in the answer")
    return name
