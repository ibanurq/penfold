"""Bringing a window to the front, and handing over the focus to the Penfold running from one started meanwhile.

Also what lets another process ask the user for something on top of a window: its number, for Windows.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.focus import bring_to_front, enable, hand_over_focus, window_number
else:
    from penfold.system.linux.focus import bring_to_front, enable, hand_over_focus, window_number

__all__ = ["bring_to_front", "enable", "hand_over_focus", "window_number"]
