"""Messages of "play on another device": hand playback over, take it
back, become the remote of a device that plays (docs/connect.md)."""
from nauta_sync.groups import CONNECT, PLAYER, REMOTE, TOGETHER
from nauta_sync.state import LEAD, State


class ConnectMessages:
    """Part of nauta_sync.hub.Hub."""

    # --- play on another device ------------------------------------------

    def _on_transfer(self, device, message):
        """Playback moves to `to`, with this device's state when it
        isn't in a group yet; `to` may be the device itself (take back)."""
        target = self._own(device, message.get("to"))
        if target is None:
            return self._error(device, "gone", "That device is not online")
        group, now = device.group, self.clock()
        if group is not None and group.kind == TOGETHER:
            return self._error(device, "busy", "Leave the listening session first")
        if target.group is not None and target.group is not group:
            return self._error(device, "busy", f"{target.name} is busy")
        if group is None:
            if target is device:
                return
            state = State.parse(message.get("state"), now)
            if state.index < 0:
                return self._on_control(device, message)
            group = self._new(CONNECT, device, state)
            group.add(device, REMOTE)
        else:
            state = group.state
            state.position, state.at = state.position_at(now), now + LEAD
            state.rev += 1
        for member in list(group.players()):
            if member.device is device:
                member.role = REMOTE
            elif member.device is not target:
                self._remove(group, member.device, "moved")
        group.add(target, PLAYER)
        self._changed(group)

    def _on_control(self, device, message):
        """Become a remote of `to`, which plays."""
        target = self._own(device, message.get("to"))
        if target is None or target is device:
            return self._error(device, "gone", "That device is not online")
        group = target.group
        if device.group is not None and device.group is not group:
            return self._error(device, "busy", "Leave the listening session first")
        if group is None:
            # It plays on its own: it sends its state with "adopt".
            target.send({"type": "share", "for": device.id})
        elif group.kind == CONNECT:
            if device.group is None:
                group.add(device, REMOTE)
                self._changed(group)
        else:
            self._error(device, "busy", f"{target.name} is listening together")

    def _on_adopt(self, device, message):
        """A device that plays on its own hands its state to a group with
        the remote that asked (`for`); it goes on playing."""
        remote = self._own(device, message.get("for"))
        if remote is None or remote is device or device.group is not None \
                or remote.group is not None:
            return
        if message.get("state") is None:
            return self._error(remote, "only-there", f"{device.name} plays music "
                               "that is only on that device")
        group = self._new(CONNECT, device, State.parse(message.get("state"), self.clock()))
        group.add(device, PLAYER)
        group.add(remote, REMOTE)
        self._changed(group)
