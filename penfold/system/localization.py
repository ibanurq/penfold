"""The language and the region of the system: the translations, how dates are written and the names of languages."""

import sys

if sys.platform == "win32":
    from penfold.system.windows.localization import (
        date_format,
        language_list,
        language_translations,
        set_up_translations,
    )
else:
    from penfold.system.linux.localization import (
        date_format,
        language_list,
        language_translations,
        set_up_translations,
    )

__all__ = ["date_format", "language_list", "language_translations", "set_up_translations"]
