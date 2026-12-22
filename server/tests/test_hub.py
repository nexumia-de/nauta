import pytest

from nauta_sync.hub import GRACE, Hub
from nauta_sync.together import MAX_WRONG
from nauta_sync.state import LEAD


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.later = []

    def __call__(self):
        return self.now

    def run_later(self):
        calls, self.later = self.later, []
        for _, fn in calls:
            fn()


@pytest.fixture
def hub():
    clock = Clock()
    h = Hub(clock, lambda seconds, fn: clock.later.append((seconds, fn)))
    h.test_clock = clock
    return h


class Dev:
    def __init__(self, hub, user, device_id, name):
        self.inbox = []
        self.hub = hub
        self.conn = object()
        self.device = hub.attach(user, device_id, name, self.inbox.append, self.conn)

    def say(self, **message):
        self.hub.receive(self.device, message)

    def last(self, kind):
        return next((m for m in reversed(self.inbox) if m["type"] == kind), None)


SONGS = [{"id": f"s{i}", "title": f"Song {i}"} for i in range(3)]


def test_devices_of_a_user_see_each_other_only(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    Dev(hub, "robin", "legion-0001", "Legion Go")
    Dev(hub, "sam", "sam-phone-01", "Sam's Phone")
    names = [d["name"] for d in phone.last("devices")["devices"]]
    assert names == ["Phone", "Legion Go"]


def test_hand_over_and_take_back(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    legion = Dev(hub, "robin", "legion-0001", "Legion Go")
    phone.say(type="transfer", to="legion-0001",
              state={"queue": SONGS, "index": 1, "position": 42, "playing": True})
    assert legion.last("group")["role"] == "player"
    assert phone.last("group")["role"] == "remote"
    state = legion.last("group")["group"]["state"]
    assert (state["index"], state["position"], state["at"]) == (1, 42, 1000 + LEAD)
    # The remote pauses it.
    phone.say(type="command", action="pause")
    assert legion.last("group")["group"]["state"]["playing"] is False
    # Back to the phone: the Legion Go stops, the phone plays alone.
    phone.say(type="transfer", to="phone-0001")
    assert legion.last("left")["reason"] == "moved"
    left = phone.last("left")
    assert left["reason"] == "alone" and left["state"]["index"] == 1
    assert phone.device.group is None and not hub.groups


def test_a_remote_of_a_device_that_plays_alone(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    legion = Dev(hub, "robin", "legion-0001", "Legion Go")
    phone.say(type="control", to="legion-0001")
    assert legion.last("share") == {"type": "share", "for": "phone-0001"}
    legion.say(type="adopt", state={"queue": SONGS, "playing": True}, **{"for": "phone-0001"})
    assert phone.last("group")["role"] == "remote"
    assert legion.last("group")["role"] == "player"


def test_no_hand_over_to_another_users_device(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    Dev(hub, "sam", "sam-phone-01", "Sam's Phone")
    phone.say(type="transfer", to="sam-phone-01", state={"queue": SONGS})
    assert phone.last("error")["code"] == "gone"


def test_the_player_gone_for_good_leaves_the_remote_paused(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    legion = Dev(hub, "robin", "legion-0001", "Legion Go")
    phone.say(type="transfer", to="legion-0001", state={"queue": SONGS, "playing": True})
    hub.detach(legion.device, legion.conn)
    members = phone.last("group")["group"]["members"]
    assert [m["online"] for m in members] == [True, False]
    hub.test_clock.now += GRACE
    hub.test_clock.run_later()
    left = phone.last("left")
    assert left["reason"] == "gone" and left["state"]["playing"] is False


def test_a_reconnect_within_the_grace_keeps_the_place(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    legion = Dev(hub, "robin", "legion-0001", "Legion Go")
    phone.say(type="transfer", to="legion-0001", state={"queue": SONGS, "playing": True})
    hub.detach(legion.device, legion.conn)
    again = Dev(hub, "robin", "legion-0001", "Legion Go")
    hub.test_clock.run_later()
    assert again.last("group")["role"] == "player"
    assert phone.device.group is not None


def test_a_second_drop_gets_its_own_grace(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    legion = Dev(hub, "robin", "legion-0001", "Legion Go")
    phone.say(type="transfer", to="legion-0001", state={"queue": SONGS, "playing": True})
    hub.detach(legion.device, legion.conn)
    again = Dev(hub, "robin", "legion-0001", "Legion Go")
    hub.detach(again.device, again.conn)
    # The first drop's timer fires while the second grace still runs.
    first, hub.test_clock.later = hub.test_clock.later[0], hub.test_clock.later[1:]
    first[1]()
    assert phone.device.group is not None and legion.device.group is not None


def test_a_malformed_message_is_refused_and_the_device_stays(hub):
    host, guest = listening(hub)
    alex = Dev(hub, "alex", "alex-laptop-1", "Alex's Laptop")
    alex.say(type="join", code=host.last("group")["group"]["code"])
    host.say(type="answer", request=["not", "hashable"], accept=True)
    assert host.last("error")["code"] == "message"
    host.say(type="command", action="pause")
    assert host.last("group")["group"]["state"]["playing"] is False


def test_a_seek_to_infinity_is_refused(hub):
    host, guest = listening(hub)
    host.say(type="command", action="seek", position=float("inf"))
    assert host.last("group")["group"]["state"]["position"] == 0.0


def listening(hub):
    host = Dev(hub, "robin", "phone-0001", "Phone")
    host.say(type="start", state={"queue": SONGS, "playing": True})
    code = host.last("group")["group"]["code"]
    guest = Dev(hub, "sam", "sam-phone-01", "Sam's Phone")
    guest.say(type="join", code=code.lower())
    request = host.last("request")
    assert request["user"] == "sam" and guest.last("waiting")
    host.say(type="answer", request=request["request"], accept=True)
    return host, guest


def test_listen_together(hub):
    host, guest = listening(hub)
    view = guest.last("group")
    assert view["role"] == "player" and len(view["group"]["members"]) == 2
    guest.say(type="command", action="add", songs=[{"id": "new"}])
    assert host.last("group")["group"]["state"]["queue"][-1]["id"] == "new"
    guest.say(type="command", action="remove", index=0)
    assert guest.last("error")["code"] == "host-only"
    guest.say(type="command", action="ended", index=0)
    host.say(type="command", action="ended", index=0)
    assert host.last("group")["group"]["state"]["index"] == 1


def test_the_host_ends_the_session(hub):
    host, guest = listening(hub)
    host.say(type="end")
    assert guest.last("left") == {"type": "left", "reason": "ended", "state": None}
    assert host.last("left")["state"]["queue"][0]["id"] == "s0"
    assert not hub.groups and not hub.codes


def test_a_guest_leaves(hub):
    host, guest = listening(hub)
    guest.say(type="leave")
    assert guest.last("left")["reason"] == "left"
    assert len(host.last("group")["group"]["members"]) == 1


def test_refused_join(hub):
    host = Dev(hub, "robin", "phone-0001", "Phone")
    host.say(type="start")
    guest = Dev(hub, "sam", "sam-phone-01", "Sam's Phone")
    guest.say(type="join", code=host.last("group")["group"]["code"])
    host.say(type="answer", request=host.last("request")["request"], accept=False)
    assert guest.last("refused") and guest.device.group is None


def test_wrong_codes_are_limited(hub):
    guest = Dev(hub, "sam", "sam-phone-01", "Sam's Phone")
    for _ in range(MAX_WRONG):
        guest.say(type="join", code="AAAAAA")
    assert guest.last("error")["code"] == "code"
    guest.say(type="join", code="AAAAAA")
    assert guest.last("error")["code"] == "too-many"
    # A new device id doesn't give the user new tries.
    other = Dev(hub, "sam", "sam-laptop-01", "Sam's Laptop")
    other.say(type="join", code="AAAAAA")
    assert other.last("error")["code"] == "too-many"


def test_unavailable_is_shown_until_the_song_changes(hub):
    host, guest = listening(hub)
    guest.say(type="unavailable", song="s0")
    members = host.last("group")["group"]["members"]
    assert members[1]["unavailable"] == "s0"
    host.say(type="command", action="next")
    assert host.last("group")["group"]["members"][1]["unavailable"] == ""


def test_ping_answers_with_the_server_time(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    phone.say(type="ping", id=3, sent=5.5)
    assert phone.last("pong") == {"type": "pong", "id": 3, "sent": 5.5, "server": 1000.0}


def test_a_song_nobody_can_play_pauses_the_group_once(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    legion = Dev(hub, "robin", "legion-0001", "Legion Go")
    phone.say(type="transfer", to="legion-0001", state={"queue": SONGS, "playing": True})
    legion.say(type="unavailable", song="s0")
    assert legion.last("group")["group"]["state"]["playing"] is False
    assert phone.last("error")["message"] == "Legion Go can't play this song"
    # Said again: no further message, or two devices that answer every
    # group view would never stop.
    count = len(legion.inbox)
    legion.say(type="unavailable", song="s0")
    assert len(legion.inbox) == count
    # Play is another try.
    phone.say(type="command", action="play")
    assert not any(m["unavailable"] for m in legion.last("group")["group"]["members"])


def test_a_song_one_of_two_can_play_goes_on(hub):
    host = Dev(hub, "robin", "phone-0001", "Phone")
    guest = Dev(hub, "sam", "sam-phone-01", "Sam's Phone")
    host.say(type="start", state={"queue": SONGS, "playing": True})
    guest.say(type="join", code=host.last("group")["group"]["code"])
    host.say(type="answer", request=host.last("request")["request"], accept=True)
    guest.say(type="unavailable", song="s0")
    assert host.last("group")["group"]["state"]["playing"] is True


def test_asking_to_join_again_replaces_the_question(hub):
    host = Dev(hub, "robin", "phone-0001", "Phone")
    guest = Dev(hub, "sam", "sam-phone-01", "Sam's Phone")
    host.say(type="start", state={"queue": SONGS})
    for _ in range(3):
        guest.say(type="join", code=host.last("group")["group"]["code"])
    assert len(hub.requests) == 1


def test_music_only_on_that_device_gets_no_remote(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    legion = Dev(hub, "robin", "legion-0001", "Legion Go")
    phone.say(type="control", to="legion-0001")
    legion.say(type="adopt", state=None, **{"for": "phone-0001"})
    assert phone.last("error")["code"] == "only-there"
    assert not hub.groups


def test_a_number_too_big_is_a_malformed_message(hub):
    phone = Dev(hub, "robin", "phone-0001", "Phone")
    phone.say(type="status", volume=10 ** 400)
    assert phone.last("error")["code"] == "message"
