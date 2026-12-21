"""What the sandbox Penfold may run in lets it do, and whether a file came through its document portal.

On Linux, the Flatpak's (outside it, nothing is taken away); Windows runs Penfold without one.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.sandbox import can_reopen_documents, from_document_portal, may_connect
else:
    from penfold.system.linux.flatpak import can_reopen_documents, from_document_portal, may_connect

__all__ = ["can_reopen_documents", "from_document_portal", "may_connect"]
