"""The service's time on this device, NTP-style (docs/connect.md#time):
each ping gives the offset seen through one round trip; the sample with
the shortest round trip of the last SAMPLES counts, since its error is
at most half of that round trip. No GTK."""
import time

SAMPLES = 8


class Clock:
    def __init__(self, now=time.time):
        self._now = now
        self._samples = []
        self.offset = 0.0
        self.round_trip = None

    def add(self, sent, server, received):
        """A pong: our time when the ping left, the service's time in the
        answer, our time when it came."""
        trip = received - sent
        if trip < 0:
            return
        self._samples = (self._samples + [(trip, server + trip / 2 - received)])[-SAMPLES:]
        self.round_trip, self.offset = min(self._samples)

    def reset(self):
        self._samples = []
        self.offset, self.round_trip = 0.0, None

    def local(self):
        return self._now()

    def now(self):
        """The service's time now."""
        return self._now() + self.offset
