"""A row of the list of downloads and uploads (nauta.offline_list,
nauta.upload_list): a title, what is going on, buttons and a bar."""
from gi.repository import Gtk, Pango


def icon_button(icon, label, clicked):
    button = Gtk.Button(icon_name=icon, valign=Gtk.Align.CENTER, tooltip_text=label)
    button.add_css_class("flat")
    button.add_css_class("circular")
    button.set_size_request(44, 44)
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])
    button.connect("clicked", clicked)
    return button


def transfer_row(title, subtitle, buttons, fraction=None):
    """The row, with a progress bar (`row.bar`) unless `fraction` is
    None."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                  margin_top=6, margin_bottom=6, margin_start=12, margin_end=6)
    line = Gtk.Box(spacing=6)
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                    valign=Gtk.Align.CENTER)
    name = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    status = Gtk.Label(label=subtitle, xalign=0, wrap=True,
                       wrap_mode=Pango.WrapMode.WORD_CHAR)
    status.add_css_class("caption")
    status.add_css_class("dimmed")
    texts.append(name)
    texts.append(status)
    line.append(texts)
    for button in buttons:
        line.append(button)
    box.append(line)
    row = Gtk.ListBoxRow(child=box, activatable=False, selectable=False)
    if fraction is not None:
        row.bar = Gtk.ProgressBar(fraction=fraction, margin_end=6)
        box.append(row.bar)
    return row


def group(title, rows):
    """A titled boxed list of `rows`."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    label = Gtk.Label(label=title, xalign=0)
    label.add_css_class("title-4")
    box.append(label)
    found = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
    found.add_css_class("boxed-list")
    for row in rows:
        found.append(row)
    box.append(found)
    return box
