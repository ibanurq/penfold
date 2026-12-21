"""What the sandbox Penfold may run in lets it do, and whether a file came through its document portal.

On Linux, the Flatpak's, in penfold/system/linux/flatpak.py: outside it, nothing is taken away.
"""

from penfold.system.linux.flatpak import can_reopen_documents, from_document_portal, permissions

__all__ = ["can_reopen_documents", "from_document_portal", "permissions"]
