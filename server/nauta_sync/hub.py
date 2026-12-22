"""Devices and groups (docs/connect.md#the-service): which devices of
which user are online, who plays and who controls, the listening
sessions with their join codes, and the messages that change them.
No I/O: each device has a `send(message)` and the hub gets the time
from `clock()` and runs things later through `later(seconds, fn)`."""
import logging

from nauta_sync.connect import ConnectMessages
from nauta_sync.groups import PLAYER, REMOTE, TOGETHER, Group
from nauta_sync.state import MAX_TEXT
from nauta_sync.together import TogetherMessages

log = logging.getLogger("nauta_sync")

# A device that went away keeps its place this long (reconnects).
GRACE = 30
# Only the host changes the order of a session's queue or removes songs.
HOST_ONLY = ("remove", "move", "clear_upcoming", "replace")


class Device:
    def __init__(self, user, device_id, name, send):
        self.user = user
        self.id = device_id
        self.key = f"{user}\n{device_id}"
        self.name = name
        self.send = send
        self.online = True
        # The connection the device is on now (the service's object).
        self.connection = None
        self.status = {}
        self.group = None
        # Counts the times it went away: only the last grace timer counts.
        self.gone = 0


def _text(value, limit=MAX_TEXT):
    return value[:limit] if isinstance(value, str) else ""


class Hub(ConnectMessages, TogetherMessages):
    def __init__(self, clock, later):
        self.clock = clock
        self.later = later
        self.devices = {}
        self.groups = {}
        self.codes = {}
        # request id -> (group, device key): joins waiting for the host.
        self.requests = {}
        # user -> (wrong codes, since)
        self.wrong = {}

    # --- connections ---------------------------------------------------

    def attach(self, user, device_id, name, send, connection):
        """A device signed in (again); returns it."""
        key = f"{user}\n{device_id}"
        device = self.devices.get(key)
        if device is None:
            device = self.devices[key] = Device(user, device_id, name, send)
        device.name, device.send, device.online = name, send, True
        device.connection = connection
        self._send_devices({user})
        if device.group is not None:
            self._send_group(device.group)
        return device

    def detach(self, device, connection):
        """The connection of a device closed. Its place in a group is
        kept for GRACE seconds."""
        if device.connection is not connection:
            return      # it is on a newer connection already
        device.online = False
        device.connection = None
        device.gone += 1
        self._send_devices({device.user})
        if device.group is not None:
            self._send_group(device.group)
        gone = device.gone
        self.later(GRACE, lambda: self._expire(device, gone))

    def _expire(self, device, gone):
        if device.online or device.gone != gone or \
                self.devices.get(device.key) is not device:
            return
        group = device.group
        if group is not None:
            if group.kind == TOGETHER and group.host is device:
                self._end(group)
            else:
                self._remove(group, device, "gone")
                self._changed(group)
        self.requests = {r: v for r, v in self.requests.items()
                         if v[1] != device.key and v[0].host is not device}
        del self.devices[device.key]
        self._send_devices({device.user})

    def receive(self, device, message):
        kind = message.get("type") if isinstance(message, dict) else None
        handler = getattr(self, f"_on_{kind}", None) if isinstance(kind, str) else None
        if handler is None:
            self._error(device, "unknown", "Unknown message")
            return
        try:
            handler(device, message)
        except (TypeError, ValueError, KeyError, IndexError, AttributeError,
                OverflowError):
            # A malformed message: refused, the connection stays.
            log.warning("bad %s message from %s", kind, device.user, exc_info=True)
            self._error(device, "message", "The sync service couldn't read that")

    # --- device messages -----------------------------------------------

    def _on_ping(self, device, message):
        device.send({"type": "pong", "id": message.get("id"),
                     "sent": message.get("sent"), "server": self.clock()})

    def _on_status(self, device, message):
        volume = message.get("volume")
        device.status = {
            "playing": message.get("playing") is True,
            "title": _text(message.get("title"), 200),
            "volume": min(1.0, max(0.0, float(volume)))
            if isinstance(volume, (int, float)) and not isinstance(volume, bool) else 1.0,
        }
        self._send_devices({device.user})

    def _on_rename(self, device, message):
        name = _text(message.get("name"), 100).strip()
        if name:
            device.name = name
            self._send_devices({device.user})
            if device.group is not None:
                self._send_group(device.group)

    def _on_volume(self, device, message):
        target = self._own(device, message.get("to"))
        value = message.get("value")
        if target is not None and isinstance(value, (int, float)):
            target.send({"type": "volume", "value": min(1.0, max(0.0, float(value)))})

    # --- shared commands -------------------------------------------------

    def _on_command(self, device, message):
        group = device.group
        action = message.get("action")
        if group is None or not isinstance(action, str):
            return self._error(device, "no-group", "Not playing on another device")
        if group.kind == TOGETHER and action in HOST_ONLY and group.host is not device:
            return self._error(device, "host-only", "Only the host can do that")
        index = group.state.index
        if group.state.apply(action, message, self.clock()):
            if group.state.index != index or action in ("play", "replace"):
                # Another song, or another try.
                for member in group.members.values():
                    member.unavailable = ""
            self._send_group(group)

    def _on_unavailable(self, device, message):
        group = device.group
        state = group.state if group is not None else None
        if state is None or state.index < 0:
            return
        song = state.queue[state.index]["id"]
        member = group.members[device.key]
        # Said once per song: every group view may make a device say it.
        if message.get("song") != song or member.unavailable == song:
            return
        member.unavailable = song
        if all(m.unavailable for m in group.players() if m.device.online):
            # Nobody hears it: the group waits instead of running on.
            state.apply("pause", {}, self.clock())
            for remote in group.members.values():
                if remote.role == REMOTE:
                    self._error(remote.device, "unplayable",
                                f"{device.name} can't play this song")
        self._send_group(group)

    # --- groups ------------------------------------------------------------

    def _new(self, kind, host, state):
        group = Group(kind, host, state)
        self.groups[group.id] = group
        return group

    def _remove(self, group, device, reason, state=None):
        group.members.pop(device.key, None)
        device.group = None
        device.send({"type": "left", "reason": reason,
                     "state": state.as_json() if state is not None else None})

    def _end(self, group):
        """The host ended the session: the host goes on with its queue,
        the others with theirs."""
        users = {m.device.user for m in group.members.values()}
        for member in list(group.members.values()):
            state = group.state if member.device is group.host else None
            self._remove(group, member.device, "ended", state)
        self._drop(group)
        self._send_devices(users)

    def _drop(self, group):
        self.groups.pop(group.id, None)
        self.codes.pop(group.code, None)
        self.requests = {r: v for r, v in self.requests.items() if v[0] is not group}
        self._send_devices({group.host.user})

    def _changed(self, group):
        """After members changed: end what can't go on, tell everyone."""
        users = {m.device.user for m in group.members.values()} | {group.host.user}
        if group.kind == TOGETHER:
            if group.host.key not in group.members:
                self._end(group)
                return
        elif not group.players() or len(group.members) < 2:
            # Nobody plays, or one device is left: it goes on alone with
            # the state (a remote paused).
            now = self.clock()
            for member in list(group.members.values()):
                state = group.state if member.role == PLAYER \
                    else group.state.paused_copy(now)
                self._remove(group, member.device, "alone" if member.role == PLAYER
                             else "gone", state)
            self._drop(group)
            self._send_devices(users)
            return
        self._send_group(group)
        self._send_devices(users)

    # --- views ---------------------------------------------------------------

    def _own(self, device, device_id):
        """An online device of the same user, by id."""
        target = self.devices.get(f"{device.user}\n{device_id}") \
            if isinstance(device_id, str) else None
        return target if target is not None and target.online else None

    def _send_group(self, group):
        view = {
            "id": group.id, "kind": group.kind, "code": group.code,
            "host": group.host.id, "hostName": group.host.name,
            "hostUser": group.host.user,
            "members": [{"id": m.device.id, "name": m.device.name,
                         "user": m.device.user, "role": m.role,
                         "online": m.device.online,
                         "unavailable": m.unavailable}
                        for m in group.members.values()],
            "state": group.state.as_json(),
        }
        for member in group.members.values():
            if member.device.online:
                member.device.send({"type": "group", "group": view,
                                    "role": member.role,
                                    "host": member.device is group.host})

    def _send_devices(self, users):
        for user in users:
            online = [d for d in self.devices.values() if d.user == user and d.online]
            view = [{"id": d.id, "name": d.name, "status": d.status,
                     "group": d.group.kind if d.group else None,
                     "role": d.group.members[d.key].role if d.group else None}
                    for d in online]
            for device in online:
                device.send({"type": "devices", "devices": view})

    def _error(self, device, code, message):
        device.send({"type": "error", "code": code, "message": message})
