---
type: Concept
title: Closed pages are freed
description: How Nauta uses the toolkit's phosh_toolkit.closing to free closed pages and dialogs, which of its own parts need more than that, and what a new page has to observe.
tags: [memory, navigation, gtk, pygobject]
resource: ../nauta/window.py
generated: { by: claude-code/2.1.332, at: 2026-12-23T16:30:00Z }
sources:
  - id: nauta-180
    resource: https://github.com/nexumia-de/nauta/issues/180
    title: Nauta, closed pages are never freed
  - id: nauta-247
    resource: https://github.com/nexumia-de/nauta/issues/247
    title: Nauta, run the tests in the shipped GNOME runtime in CI
---

Why a closed page stays in memory, how `phosh_toolkit.closing` frees it
and what every app has to observe (late answers, `waiting`,
`weakly()`): the toolkit's
[closed pages](../../phosh-toolkit/docs/closed-pages.md). It began here
(#180) and moved there with #207. This page has what is special to Nauta.

# In Nauta

* The window has the one `closing.Closer("nauta")` as `window.closer`.
  Sign Out and the sign-in replace the pages through `closer.replace()`.
* **Downloaded Music** is a subpage of the preferences, which the toolkit
  frees only with the dialog; the page hands itself to
  `closer.when_out()` when it is hidden.
* **Widgets inside a page** whose own children call them (song rows, the
  swipe, drag handles, Next Up, the discography) connect those handlers
  with the toolkit's `widgets.weakly()` or `widget.weak_ref()`. Rows that a
  reload replaces are freed for the same reason.
* **Never Python's `weakref.ref(widget)`.** The PyGObject of the GNOME 51
  runtime (3.58.1) drops a widget's Python object as soon as no Python
  code refers to it, while the widget is still shown; the reference is
  then dead. With it the "⋮" menu, the swipe and the drag handle of the
  song rows did nothing in the Flatpak (v0.7.0 to v0.7.2), although every
  test passed on Ubuntu's PyGObject.[^nauta-247] The same in a test proves
  nothing: watch `widget.weak_ref()`.
* **The handlers of an `Adw.Breakpoint`** in a page go through `weakly()`:
  with libadwaita 1.10.0 a breakpoint stays when its `AdwBreakpointBin` is
  gone (tried in a bare window; not so with 1.5.0), and its handlers kept
  every closed Now Playing page.[^nauta-247]
* Handlers on objects that outlive the page (likes, downloads) go through
  `offline_button.follow()`, or are disconnected when the page's parent
  is gone.

# For a new page

* `LoadingPage` asks `closed()` for its subclasses before a late answer
  touches the page; other pages ask themselves.
* A popover menu goes through `actions.popup()`: GTK crashes when the
  widget a popover is attached to is freed first, by the menu's own action
  (Remove from Queue) or while the menu is open.
* Add the page to `tests/test_closed_pages_ui.py`.

# Measured

Memory of the process from the 5th to the 30th time a page was opened and
closed,[^nauta-180] demo library, Ubuntu 24.04, one run each, all pages
one after another in one process:

| Page         | Before       | After        |
| ------------ | ------------ | ------------ |
| Album        | 257 → 274 MB | 255 → 258 MB |
| Liked Songs  | 299 → 317 MB | 281 → 281 MB |
| Lyrics       | 346 → 353 MB | 311 → 311 MB |
| Now Playing  | 384 → 412 MB | 337 → 339 MB |
| Artist       | 429 → 439 MB | 351 → 351 MB |

Not measured on the phone, nor with the GTK of the GNOME runtime.

[^nauta-180]: nexumia-de/nauta#180 and its pull request nexumia-de/nauta#188.
[^nauta-247]: nexumia-de/nauta#247 and its pull request.
