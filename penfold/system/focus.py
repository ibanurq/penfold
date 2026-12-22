"""Handing over the focus, from a Penfold started while another one runs to that one, which shows what it asks for."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.focus import hand_over_focus
else:
    from penfold.system.linux.focus import hand_over_focus

__all__ = ["hand_over_focus"]
