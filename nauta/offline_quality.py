"""The quality of downloaded songs and the space limit (docs/offline.md):
the original file, or Opus converted by the server at a fixed bitrate.
Pure data, no GTK."""
from dataclasses import dataclass

ORIGINAL = "original"
# The codec asked for the original file (`format=raw`).
RAW = "raw"
# Space limits offered, in GB (decimal, like the disk's own figures);
# 0 is no limit.
LIMITS = (0, 1, 2, 4, 8, 16)


@dataclass(frozen=True)
class Quality:
    key: str
    name: str
    bitrate: int = 0      # kbit/s of the conversion; 0: the original file
    hint: str = ""        # what it takes, for the preferences

    @property
    def converted(self):
        return self.bitrate > 0

    def estimate(self, seconds):
        """Bytes of a converted song of `seconds` (a guess: the server
        sends the length of nothing it has not made yet)."""
        return int(self.bitrate * 125 * (seconds or 0))


QUALITIES = (
    Quality(ORIGINAL, "Original", 0, "Lossless files: about 400 MB per hour"),
    Quality("opus-256", "Very High", 256, "Opus 256 kbit/s, about 115 MB per hour"),
    Quality("opus-160", "High", 160, "Opus 160 kbit/s, about 72 MB per hour"),
    Quality("opus-96", "Normal", 96, "Opus 96 kbit/s, about 43 MB per hour"),
)


def lookup(key):
    """The quality with this key; an unknown one counts as the original."""
    return next((q for q in QUALITIES if q.key == key), QUALITIES[0])


def limit_bytes(gigabytes):
    """The limit in bytes, None for no limit."""
    return gigabytes * 1000 ** 3 if gigabytes and gigabytes > 0 else None


def limit_name(gigabytes):
    return f"{gigabytes} GB" if gigabytes else "No Limit"
