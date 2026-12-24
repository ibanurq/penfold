"""Bringing a window to the front, and handing over the focus to the Penfold running from one started meanwhile."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.focus import bring_to_front, hand_over_focus
else:
    from penfold.system.linux.focus import bring_to_front, hand_over_focus

__all__ = ["bring_to_front", "hand_over_focus"]
