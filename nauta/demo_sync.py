"""NAUTA_DEMO: the sync service itself (server/nauta_sync) in a thread,
signed in against the demo Navidrome, with made-up devices
(docs/connect.md#demo): the demo user's Legion Go and desktop, which
take playback over, and two other users' phones, which join a listening
session as soon as the demo user starts one (without the host's
confirmation, for screenshots and UI tests). No GTK."""
import nauta.sync  # noqa: F401  (finds nauta_sync)
from nauta_sync.groups import PLAYER, TOGETHER
from nauta_sync.service import Service

# Seconds between two looks for a session the guests can join.
LOOK = 0.2


class FakeDevice:
    def __init__(self, sync, user, device_id, name, playing=""):
        self.sync = sync
        self.user, self.id, self.name = user, device_id, name
        self.playing = playing
        self.device = None

    def attach(self, hub):
        self.device = hub.attach(self.user, self.id, self.name, self.receive, self)
        hub.receive(self.device, {"type": "status", "playing": bool(self.playing),
                                  "title": self.playing, "volume": 0.8})

    def receive(self, message):
        hub = self.sync.service.hub
        if message.get("type") == "share":
            hub.receive(self.device, {"type": "adopt", "for": message["for"],
                                      "state": {"queue": [], "playing": False}})
        elif message.get("type") == "volume":
            hub.receive(self.device, {"type": "status", "playing": False,
                                      "title": "", "volume": message["value"]})


class DemoSync:
    def __init__(self, navidrome_url, user):
        self.service = Service(navidrome_url, "127.0.0.1", 0).start_in_thread()
        self.own = [FakeDevice(self, user, "demo-legion-go", "Legion Go"),
                    FakeDevice(self, user, "demo-desktop", "Desktop")]
        self.guests = [FakeDevice(self, "sam", "demo-sam-phone", "Sam's Phone"),
                       FakeDevice(self, "alex", "demo-alex-laptop", "Alex's Laptop")]
        self.service.call(self._start)

    @property
    def url(self):
        return self.service.url

    def _start(self):
        hub = self.service.hub
        for fake in self.own + self.guests:
            fake.attach(hub)
        self._look()

    def _look(self):
        hub = self.service.hub
        for group in list(hub.groups.values()):
            if group.kind == TOGETHER and not any(
                    g.device.group is group for g in self.guests):
                for guest in self.guests:
                    if guest.device.group is None:
                        group.add(guest.device, PLAYER)
                hub._changed(group)
        self.service.loop.call_later(LOOK, self._look)
