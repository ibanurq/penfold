"""Running a module of Penfold apart, in a process of its own, and what the one that signs needs of the system.

Penfold signs in a process apart (penfold/signing/worker.py): a fault of the library it uses, GnuTLS, does not close
Penfold, and the key of a certificate is only in the memory of a process that ends once it is not needed.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.own_processes import keep_memory_private, load_gnutls, start_own_module
else:
    from penfold.system.linux.own_processes import keep_memory_private, load_gnutls, start_own_module

__all__ = ["keep_memory_private", "load_gnutls", "start_own_module"]
