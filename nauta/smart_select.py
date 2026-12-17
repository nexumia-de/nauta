"""Which songs the smart downloads keep (docs/smart-downloads.md). Subsonic
has no "most played songs" call, so this combines, in this order:

1. Nauta's own play history (last 90 days), weighted by plays and how
   recent they are: a play counts half after HALF_LIFE_DAYS.
2. The most played songs (`playCount`) of the albums the server lists as
   played most often and most recently (`getAlbumList2` `frequent`,
   `recent`), for what was played on other clients.
3. Liked Songs.

Songs the user's own downloads hold are covered and not chosen. Pure
functions, no GTK, no network."""
from nauta.play_history import DAY_MS

HALF_LIFE_DAYS = 14
# Fields of a server song kept between two full refreshes.
SONG_FIELDS = ("id", "title", "album", "artist", "albumId", "artistId",
               "track", "discNumber", "year", "coverArt", "duration",
               "suffix", "size", "contentType", "bitRate", "replayGain",
               "playCount", "displayAlbumArtist", "albumArtists")


def weight(plays, now):
    """What a song's plays (times in ms) count: 1 for a play now, 1/2
    for one HALF_LIFE_DAYS ago."""
    half_life = HALF_LIFE_DAYS * DAY_MS
    return sum(0.5 ** (max(0, now - t) / half_life) for t in plays)


def played_songs(albums):
    """The songs of `albums` (getAlbum answers, best first) that were
    played on the server, most played first; ties keep the albums'
    order."""
    songs = [s for album in albums for s in album.get("song") or []
             if (s.get("playCount") or 0) > 0 and not s.get("isVideo")]
    songs.sort(key=lambda s: -s["playCount"])
    return [trim(s) for s in songs]


def trim(song):
    return {k: song[k] for k in SONG_FIELDS if song.get(k) is not None}


def select(history, server, liked, covered, count, now):
    """Up to `count` song dicts, best first. `history` is
    play_history.History.songs, `server` the result of played_songs(),
    `liked` the songs of getStarred2, `covered` the ids the user's own
    downloads hold."""
    chosen = {}

    def take(song):
        song_id = song.get("id")
        if song_id and song_id not in covered and song_id not in chosen:
            chosen[song_id] = song
        return len(chosen) >= count

    if count <= 0:
        return []
    ranked = sorted(history.items(), key=lambda item: (
        -weight(item[1]["plays"], now), -max(item[1]["plays"]), item[0]))
    for song_id, entry in ranked:
        if take(dict(entry["song"], id=song_id)):
            return list(chosen.values())
    for song in list(server) + [trim(s) for s in liked if not s.get("isVideo")]:
        if take(song):
            break
    return list(chosen.values())


def least_wanted(song_ids, done, last_played):
    """`song_ids` (the smart downloads, best first) in the order they
    give way to the user's downloads: songs not on the phone yet first
    (they take no room but would compete for it), then the least
    recently played, the lower ranked among equals. `done(id)` tells
    whether a song is on the phone, `last_played(id)` its last play on
    this phone in ms (0: never)."""
    rank = {song_id: n for n, song_id in enumerate(song_ids)}
    return sorted(song_ids, key=lambda i: (done(i), last_played(i), -rank[i]))
