"""The window's part of the sync service (docs/connect.md): the follower
on the player, toasts for what happens, and the host's question when
someone wants to join."""
from gi.repository import Adw, GLib

from nauta.sync.follower import Follower

LEFT = {
    "moved": "Playing on another device now",
    "ended": "The listening session ended",
    "gone": "The other device is gone. Paused here.",
}


def attach(window, link):
    follower = Follower(window.player, link, toast=window.toast)
    link.connect("notice", lambda l, message: window.toast(message))
    link.connect("request", lambda l, request, name, user:
                 ask(window, link, request, name, user))
    link.connect("left", lambda l, reason, state:
                 reason in LEFT and window.toast(LEFT[reason]))
    return follower


def ask(window, link, request, name, user):
    """Someone wants to join our session: only the host lets them in."""
    dialog = Adw.AlertDialog(
        heading="Let In?",
        body=GLib.markup_escape_text(f"{name} ({user}) wants to listen together."))
    dialog.add_response("not-now", "Not Now")
    dialog.add_response("let-in", "Let In")
    dialog.set_response_appearance("let-in", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("let-in")
    dialog.connect("response", lambda d, response:
                   link.answer(request, response == "let-in"))
    dialog.present(window)
