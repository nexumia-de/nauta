"""Messages of "listen together": start a session with a join code,
ask to join, let in or refuse, leave, end (docs/connect.md)."""
import secrets

from nauta_sync.groups import PLAYER, TOGETHER
from nauta_sync.state import State

# Join codes: no 0/O or 1/I to mix up.
CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
# Wrong join codes a user may try within WRONG_WINDOW seconds, counted
# per user: a device id is the device's own choice.
MAX_WRONG = 5
WRONG_WINDOW = 600


def normal_code(code):
    return "".join(c for c in str(code).upper() if c.isalnum())[:CODE_LENGTH * 2]


class TogetherMessages:
    """Part of nauta_sync.hub.Hub."""

    # --- listening together ----------------------------------------------

    def _on_start(self, device, message):
        if device.group is not None:
            return self._error(device, "busy", "Already in a session")
        group = self._new(TOGETHER, device, State.parse(message.get("state"), self.clock()))
        while not group.code or group.code in self.codes:
            group.code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        self.codes[group.code] = group
        group.add(device, PLAYER)
        self._changed(group)

    def _on_join(self, device, message):
        if device.group is not None:
            return self._error(device, "busy", "Leave the session first")
        now = self.clock()
        count, since = self.wrong.get(device.user, (0, now))
        if now - since > WRONG_WINDOW:
            count, since = 0, now
        if count >= MAX_WRONG:
            return self._error(device, "too-many", "Too many wrong codes. Try again later.")
        group = self.codes.get(normal_code(message.get("code", "")))
        if group is None:
            self.wrong[device.user] = (count + 1, since)
            return self._error(device, "code", "No session with this code")
        # One question per device: asking again replaces the first one.
        self.requests = {r: v for r, v in self.requests.items() if v[1] != device.key}
        request = secrets.token_hex(8)
        self.requests[request] = (group, device.key)
        group.host.send({"type": "request", "request": request,
                         "name": device.name, "user": device.user})
        device.send({"type": "waiting", "host": group.host.name})

    def _on_answer(self, device, message):
        group, key = self.requests.pop(message.get("request"), (None, None))
        joiner = self.devices.get(key)
        if group is None or group.host is not device or joiner is None:
            return
        if self.groups.get(group.id) is not group or joiner.group is not None:
            return
        if message.get("accept") is True:
            group.add(joiner, PLAYER)
            self._changed(group)
        else:
            joiner.send({"type": "refused"})

    def _on_leave(self, device, message):
        group = device.group
        if group is None:
            return
        if group.kind == TOGETHER and group.host is device:
            self._end(group)
            return
        self._remove(group, device, "left")
        self._changed(group)

    def _on_end(self, device, message):
        group = device.group
        if group is not None and group.kind == TOGETHER and group.host is device:
            self._end(group)
