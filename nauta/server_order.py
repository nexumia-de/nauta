"""The order Navidrome gives artists and albums, for the local ones put
between them (nauta.local_merge). Read from its source at d1e7ece
(docs/subsonic-api.md#order): the server sends the name it sorts by as
`sortName`; the name of a local item is changed as the server would. Pure
functions. No GTK."""
import string
import unicodedata

# The letters Navidrome writes without their accent; it leaves others
# (č, ń in upper case) as they are.
_ACCENTED = ("ÀÁÂÃÄÅĂÇÈÉÊËÌÍÎÏÑÒÓÔÕÖŘŚȘŞŠȚÙÚÜÛÝ"
             "àáâãäåăçèéêëìíîïñńòóôõōöřśșşšțùúûūüýÿż")
_LETTERS = str.maketrans({
    **{c: unicodedata.normalize("NFD", c)[0] for c in _ACCENTED},
    "Æ": "AE", "Ð": "D", "Ł": "L", "Ø": "O", "Œ": "OE", "Þ": "TH", "ẞ": "SS",
    "æ": "ae", "ð": "d", "ł": "l", "ø": "o", "œ": "oe", "þ": "th", "ß": "ss"})
_SIGNS = str.maketrans({**dict.fromkeys("‘’‛′", "'"),
                        **dict.fromkeys("＂〃ˮײ᳓″‶˶ʺ“”˝‟", '"'),
                        **dict.fromkeys("‐–—−―", "-")})
# Its database compares without the case of A–Z only.
_NOCASE = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def sort_name(name, articles=()):
    """The name Navidrome sorts an artist or album by when no sort tag is
    used: without accents and the first of `articles` it starts with."""
    name = (name or "").translate(_LETTERS).strip()
    article = next((a for a in articles if name.startswith(a + " ")), "")
    return name[len(article):].strip().lower().translate(_SIGNS)


def _index(key):
    """The place of a sort name's group in getArtists: "#" for all but
    the letters A–Z, these, "[Unknown]"."""
    if key.startswith("["):
        return 2
    return 1 if "a" <= key[:1] <= "z" else 0


class Order:
    """Sort keys for the server's items and the local ones alike.
    `artists` are all of the server's, `articles` its `ignoredArticles`,
    `same` {local artist id: id of the server's artist of that name}.
    Without `navidrome` its groups and its place for compilations are left
    out: other servers (gonic) sort by the names alone."""

    def __init__(self, artists, articles="", same=None, navidrome=True):
        self._navidrome = navidrome
        self._articles = (articles or "").split()
        self._artists = {a["id"]: self._name(a) for a in artists}
        self._same = same or {}

    def _name(self, item):
        return (item.get("sortName") or
                sort_name(item.get("name"), self._articles)).translate(_NOCASE)

    def _album_artist(self, album):
        artist_id = album.get("artistId")
        known = self._artists.get(self._same.get(artist_id, artist_id))
        return known if known is not None else self._name({"name": album.get("artist")})

    def artist(self, artist):
        """getArtists."""
        key = self._name(artist)
        return _index(key) if self._navidrome else 0, key

    def by_name(self, album):
        """getAlbumList2 alphabeticalByName."""
        return self._name(album), self._album_artist(album)

    def by_artist(self, album):
        """getAlbumList2 alphabeticalByArtist: Navidrome has its
        compilations last."""
        return (self._navidrome and bool(album.get("isCompilation")),
                self._album_artist(album), self._name(album))
