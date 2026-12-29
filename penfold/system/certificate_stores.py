"""The certificates the system keeps for the user, to sign with them: where they are, and opening a store of them.

certificate_stores() says where there are, with nothing opened. open_store() opens one of those places: only the process
apart that signs does it (penfold/signing/worker.py), and only one each time it runs.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.certificate_stores import certificate_stores, open_store
else:
    from penfold.system.linux.certificate_stores import certificate_stores, open_store

__all__ = ["certificate_stores", "open_store"]
