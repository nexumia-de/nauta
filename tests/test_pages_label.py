"""The centred label helper of nauta.pages. Needs a display."""

import gi
import pytest

gi.require_version("Gtk", "4.0")
from nauta.pages import label  # noqa: E402


def test_a_label_gets_each_class_of_the_tuple():
    widget = label("Two albums", ("caption", "dimmed"))
    assert widget.has_css_class("dimmed")
    assert widget.has_css_class("caption")


def test_a_bare_string_is_refused_instead_of_split_into_letters():
    with pytest.raises(TypeError):
        label("Two albums", "dimmed")
