"""A group of devices: who is in it with which role, and its state.
"Connect" groups have one player and remotes of the same user;
"together" groups (listening sessions) have a host and players of any
user (docs/connect.md#groups)."""
import secrets

CONNECT, TOGETHER = "connect", "together"
PLAYER, REMOTE = "player", "remote"


class Member:
    def __init__(self, device, role):
        self.device = device
        self.role = role
        self.unavailable = ""


class Group:
    def __init__(self, kind, host, state):
        self.id = secrets.token_hex(8)
        self.kind = kind
        self.host = host
        self.state = state
        self.code = ""
        self.members = {}

    def add(self, device, role):
        member = self.members.get(device.key)
        if member is None:
            member = self.members[device.key] = Member(device, role)
        member.role = role
        device.group = self

    def players(self):
        return [m for m in self.members.values() if m.role == PLAYER]


