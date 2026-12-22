"""Session tokens for reconnects: random, in memory only, TTL seconds."""
import secrets

TTL = 12 * 3600


class Tokens:
    def __init__(self, clock, ttl=TTL):
        self.clock = clock
        self.ttl = ttl
        self._users = {}

    def issue(self, user):
        self._purge()
        token = secrets.token_urlsafe(32)
        self._users[token] = (user, self.clock() + self.ttl)
        return token

    def user(self, token):
        entry = self._users.get(token) if isinstance(token, str) else None
        if entry is None or entry[1] < self.clock():
            return None
        return entry[0]

    def _purge(self):
        now = self.clock()
        self._users = {t: e for t, e in self._users.items() if e[1] >= now}
