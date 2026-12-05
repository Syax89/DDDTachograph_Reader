"""Keyboard access: the window's shortcuts and labels that act as buttons.

Two helpers, shared by the main window and the day-detail window:

* :func:`shortcut_sequences` — the Tk event sequences of one shortcut letter:
  Ctrl on every platform, plus Cmd on macOS, each in both cases (Caps Lock or
  Shift must not disable it).
* :func:`make_keyboard_button` — a ``tk.Label`` that the mouse clicks becomes a
  control the keyboard can reach with Tab and use with Enter or Space, and that
  shows where the focus is with a ring in the accent colour.

A control only the mouse can use is not usable by everyone (WCAG 2.1.1), and a
fleet manager who works from the keyboard should not have to reach for it.
"""
import sys

from app.theme import ACCENT

#: The keys that activate a focused control, as on a real button.
ACTIVATE_KEYS = ("<Return>", "<KP_Enter>", "<space>")

#: Width of the focus ring, in pixels. The ring is drawn in the background
#: colour while the control has no focus, so it never moves the layout.
FOCUS_RING = 2


def shortcut_sequences(key, platform=None):
    """Tk sequences for the shortcut *key* (``"o"`` → Ctrl+O, Cmd+O on macOS)."""
    platform = sys.platform if platform is None else platform
    modifiers = ["Control"] + (["Command"] if platform == "darwin" else [])
    return [f"<{modifier}-{letter}>"
            for modifier in modifiers for letter in (key.lower(), key.upper())]


def make_keyboard_button(widget, command, ring_background):
    """Let the keyboard reach and use the clickable label *widget*.

    *command* is called with no argument on Enter, keypad Enter or Space;
    *ring_background* is the colour behind the widget, which the ring takes
    while the widget does not have the focus.
    """
    widget.configure(takefocus=1, highlightthickness=FOCUS_RING,
                     highlightcolor=ACCENT, highlightbackground=ring_background)

    def _activate(_event=None):
        command()
        return "break"

    for sequence in ACTIVATE_KEYS:
        widget.bind(sequence, _activate)
    return widget
