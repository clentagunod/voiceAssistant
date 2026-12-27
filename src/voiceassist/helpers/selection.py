"""Prints the text that is selected with the mouse, in whatever program. X11 calls it "primary".

/usr/bin/python3 -I selection.py
"""

import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402 - only after their versions were chosen

if __name__ == "__main__":
    sys.stdout.write(Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY).wait_for_text() or "")
