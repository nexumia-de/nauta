---
type: Concept
title: Closed pages are freed
description: Why a closed page stayed in memory for good, how nauta/closing.py lets go of pages and dialogs, and what new pages have to observe.
tags: [memory, navigation, gtk, pygobject]
resource: ../nauta/closing.py
generated: { by: claude-code/2.1.332, at: 2026-12-23T10:20:00Z }
sources:
  - id: nauta-180
    resource: https://github.com/nexumia-de/nauta/issues/180
    title: Nauta, closed pages are never freed
---

# Why they stayed

A button's handler that refers to its page (`self._on_like`, a lambda
with `self`) keeps the page alive: page → its content → button → handler
→ page. Python's cycle collector follows a widget's handlers only while
nobody but Python holds the widget, and the button's parent holds it too.
So every page, and every song row, stayed until the app quit.[^nauta-180]

# How they go

* **Pages and dialogs**: `closing.follow()` (in the window) watches the
  navigation view's `popped` and the window's dialogs, `closing.replace()`
  the pages that Sign Out and the sign-in replace. Once the page has no
  parent any more (it is drawn while it slides out) it loses its content
  and its attributes that are widgets in it; GTK then frees the content
  with its handlers. Only Nauta's own classes and plain `Adw.Dialog` and
  `Adw.AlertDialog`: the toolkit's pages may get late answers.
* **Widgets inside a page** whose own children call them (song rows, the
  swipe, drag handles, Next Up, the discography) connect those handlers
  with the toolkit's `widgets.weakly()` or a weak reference. Rows that a
  reload replaces are freed for the same reason.
* Handlers on objects that outlive the page (likes, downloads) go through
  `offline_button.follow()`, or are disconnected when the page's parent
  is gone.

# For a new page

* A late answer (`window.read`, `tasks.run`, an idle callback) checks
  `closing.closed(self)` before it touches the page: its widgets are gone.
  `LoadingPage` does that for its subclasses.
* An answer that must still read the page's fields (saving a form) makes
  the property `waiting` true until it came; the page is kept that long.
  A page of the toolkit on top of a waiting dialog (the proxy's login) is
  popped, which ends the wait.
* A popover menu goes through `actions.popup()`: GTK crashes when the
  widget a popover is attached to is freed first, by the menu's own action
  (Remove from Queue) or while the menu is open.
* Add the page to `tests/test_closed_pages_ui.py`.

# Findings

* **No `run_dispose()`**: disposing the parts of a closed page from
  outside crashed (a segmentation fault in PyGObject) or looped for ever
  in `gtk_widget_unparent()`, GTK 4.14.5.
* libadwaita 1.5.0 forgets `Adw.Dialog.close()` while the dialog still
  opens.
* The toolkit's folder rows and connection form are freed too, from
  `v0.22.0` on
  ([closed pages](../../phosh-toolkit/docs/shared-connection.md#closed-pages-weakly)).
  Its forms are no widgets: a page keeps the one it shows
  (`self.form = …`), or its rows do nothing.

Memory of the process from the 5th to the 30th time a page was opened and
closed, demo library, Ubuntu 24.04, one run each, all pages one after
another in one process:

| Page         | Before       | After        |
| ------------ | ------------ | ------------ |
| Album        | 257 → 274 MB | 255 → 258 MB |
| Liked Songs  | 299 → 317 MB | 281 → 281 MB |
| Lyrics       | 346 → 353 MB | 311 → 311 MB |
| Now Playing  | 384 → 412 MB | 337 → 339 MB |
| Artist       | 429 → 439 MB | 351 → 351 MB |

Not measured on the phone, nor with the GTK of the GNOME runtime.
