"""Playlists of songs only on this phone (docs/local-music.md#phone-playlists):
made, renamed and deleted in the phone's file until one of their songs is
on the server; then the server gets the playlist and the songs it lacks
become local entries of it. The bookkeeping, part of
nauta.local_state.LocalState. No GTK."""
import uuid

from nauta.local_library import is_local

# The ids of these playlists, so a page can tell them from the server's.
PREFIX = "local-pl:"


def is_phone(playlist_id):
    return str(playlist_id or "").startswith(PREFIX)


class PhonePlaylists:
    """`playlists` {id: {"name"}}; their songs are in `entries`, like the
    local entries of a server's playlist, all with `after` None. A song
    of the server waits there too while the server can't be reached.
    `became` {id: the server's id} of those made on the server since the
    start: what was opened before (a page, a dialog, an Undo) finds the
    playlist with current()."""

    def __init__(self):
        self.playlists = {}
        self.became = {}
        # Those being made: {id: {local song id: server song} found since}.
        self._making = {}

    def phone_playlists(self):
        """The playlists as the lists show them, by name."""
        found = []
        for playlist_id, playlist in self.playlists.items():
            songs = [e["song"] for e in self.entries.get(playlist_id, ())]
            found.append({
                "id": playlist_id, "name": playlist["name"],
                "songCount": len(songs),
                "duration": sum(s.get("duration") or 0 for s in songs),
                "coverArt": next((s["coverArt"] for s in songs
                                  if s.get("coverArt")), None)})
        return sorted(found, key=lambda p: p["name"].casefold())

    def current(self, playlist):
        """`playlist` as it is known now: with the server's id when it was
        made there meanwhile."""
        return {**playlist, "id": self.became.get(playlist["id"], playlist["id"])}

    def create(self, name, songs=()):
        """Make a playlist on the phone; the playlist."""
        playlist_id = PREFIX + uuid.uuid4().hex
        self.playlists[playlist_id] = {"name": name}
        self.append(playlist_id, songs)
        return {"id": playlist_id, "name": name}

    def append(self, playlist_id, songs):
        """Add songs, the server's too, at the end."""
        self.entries.setdefault(playlist_id, []).extend(
            self.new_entry(None, song) for song in songs)
        self._changed()

    def rename(self, playlist_id, name):
        self.playlists[playlist_id] = {"name": name}
        self._changed()

    def delete(self, playlist_id):
        """Take out a playlist; what undelete() puts back."""
        deleted = (playlist_id, self.playlists.pop(playlist_id),
                   self.entries.pop(playlist_id, []))
        self._changed()
        return deleted

    def undelete(self, deleted):
        playlist_id, playlist, entries = deleted
        self.playlists[playlist_id] = playlist
        self.entries[playlist_id] = entries
        self._changed()

    # --- made on the server -------------------------------------------

    def on_server(self, found):
        """`found` {local song id: the server's song}: the phone's playlists
        hold the server's songs instead, so they wait for the server
        (waiting()). Whether there were any."""
        changed = False
        for playlist_id in self.playlists:
            for entry in self.entries.get(playlist_id, ()):
                song = found.get(entry["song"]["id"])
                if song is not None:
                    entry["song"] = self.new_entry(None, song)["song"]
                    changed = True
        if changed:
            self._changed()
        return changed

    def waiting(self):
        """The ids of the playlists that hold a song of the server: they
        could not be made there yet."""
        return [i for i in self.playlists
                if any(not is_local(e["song"]["id"]) for e in self.entries.get(i, ()))]

    def start_making(self, playlist_id, found):
        """The songs the server has of a playlist, to make it there:
        {entry key: server song} in the order shown; `found` is {local
        song id: server song}. None when there is nothing to make or it is
        being made (then `found` is kept for making_ended()): it is not made
        twice."""
        if playlist_id in self._making:
            self._making[playlist_id].update(found)
            return None
        if playlist_id not in self.playlists:
            return None
        songs = {}
        for entry in self.entries.get(playlist_id, ()):
            song = entry["song"]
            song = found.get(song["id"]) if is_local(song["id"]) else song
            if song is not None:
                songs[entry["key"]] = song
        if not songs:
            return None
        self._making[playlist_id] = {}
        return songs

    def is_making(self, playlist_id):
        """Whether the server is asked to make it: what is added now is
        sent after the answer."""
        return playlist_id in self._making

    def making_ended(self, playlist_id):
        """The server answered. The songs found since start_making()."""
        return self._making.pop(playlist_id, {})

    def made(self, playlist_id, server_id, songs):
        """The server made the playlist with `songs` (of start_making). The
        phone keeps the other songs as entries after the server song before
        them. (name, [server song ids]) as the playlist is now, for edits
        made meanwhile; None when it was deleted."""
        if playlist_id not in self.playlists:
            return None
        after, server, kept = None, [], []
        for entry in self.entries.pop(playlist_id, []):
            song = songs.get(entry["key"])
            if song is None and not is_local(entry["song"]["id"]):
                song = entry["song"]
            if song is None:
                kept.append({**entry, "after": after})
            else:
                after = song["id"]
                server.append(after)
        self.entries[server_id] = kept
        self.became[playlist_id] = server_id
        name = self.playlists.pop(playlist_id)["name"]
        self._changed()
        return name, server
