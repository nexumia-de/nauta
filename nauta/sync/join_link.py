"""The link that joins a listening session, nauta://join/<code>
(docs/connect.md#the-join-link). No GTK."""
from urllib.parse import urlsplit

import nauta.sync  # noqa: F401  (finds nauta_sync)
from nauta_sync.together import CODE_LENGTH, CODE_LETTERS

SCHEME = "nauta"
ACTION = "join"


def link_for(code):
    return f"{SCHEME}://{ACTION}/{code}"


def code_in(uri):
    """The join code in a link, or None for any other link."""
    try:
        parts = urlsplit(uri)
    except ValueError:
        return None
    code = parts.path.strip("/").upper()
    if parts.scheme != SCHEME or parts.netloc.lower() != ACTION \
            or len(code) != CODE_LENGTH or not set(code) <= set(CODE_LETTERS):
        return None
    return code


def spaced(code):
    """As people read it: ABC 234."""
    return f"{code[:3]} {code[3:]}"
