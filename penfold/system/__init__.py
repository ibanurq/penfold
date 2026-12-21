"""System layer: what depends on the system Penfold runs on, behind functions that do not (only here: a test).

Each file here gives the rest of Penfold the same functions on every system, and picks those of the system it runs on:
Linux's, and the Flatpak's, are in linux/; Windows', in windows/. What both share is in shared/.
"""
