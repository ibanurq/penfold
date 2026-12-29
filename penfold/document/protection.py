"""Protection: the passwords and permissions of a PDF (ISO 32000-2, 7.6), read, chosen and written on saving.

A PDF may ask for a password to be opened (its opening password, the standard's "user password") and say what whoever
opens it may do (its permissions). The permissions count only while it has a permissions password (the standard's
"owner password"): whoever types that one may do everything. Penfold writes them encrypted with AES-256.

Penfold may not know every password of a PDF it opened: its permissions password, unless that one was typed; its
opening password, when the PDF was opened with its permissions password (AES-256 does not let it be found from the
other). A protection as read keeps them unknown (None). Saving leaves the PDF's protection as it is unless another one
was chosen, and a protection is only written with both passwords known.
"""

from dataclasses import dataclass, field, fields

import pikepdf


@dataclass(frozen=True)
class Allowed:
    """What a protected PDF allows whoever opens it without its permissions password, as the switches show it.

    Each one is as it was set; effective tells what they allow together (allowed, denied and permissions use it).
    """

    print: bool = True
    print_high_quality: bool = True
    """Only with print."""
    modify: bool = True
    copy: bool = True
    annotate: bool = True
    """Add and change annotations, and fill in forms."""
    fill_forms: bool = True
    """Included in annotate."""
    assemble: bool = True
    """Insert, turn and delete pages, and change bookmarks."""

    @classmethod
    def of(cls, pdf: pikepdf.Pdf) -> "Allowed":
        """Read what a PDF allows; a PDF that is not encrypted allows everything."""
        if not pdf.is_encrypted:
            return cls()
        allow = pdf.allow
        return cls(
            print=allow.print_lowres or allow.print_highres,
            print_high_quality=allow.print_highres,
            modify=allow.modify_other,
            copy=allow.extract,
            annotate=allow.modify_annotation,
            fill_forms=allow.modify_form or allow.modify_annotation,
            assemble=allow.modify_assembly,
        )

    @property
    def effective(self) -> "Allowed":
        """What is allowed in the end: printing in high quality needs printing; annotating includes filling forms."""
        return Allowed(
            print=self.print,
            print_high_quality=self.print and self.print_high_quality,
            modify=self.modify,
            copy=self.copy,
            annotate=self.annotate,
            fill_forms=self.fill_forms or self.annotate,
            assemble=self.assemble,
        )

    @property
    def allowed(self) -> list[str]:
        """The names of what is allowed in the end, in the order of the class."""
        effective = self.effective
        return [item.name for item in fields(effective) if getattr(effective, item.name)]

    @property
    def denied(self) -> list[str]:
        """The names of what is denied in the end, in the order of the class."""
        effective = self.effective
        return [item.name for item in fields(effective) if not getattr(effective, item.name)]

    def permissions(self) -> pikepdf.Permissions:
        """The permissions to write; extracting for accessibility is always allowed (PDF 2.0 ignores it)."""
        effective = self.effective
        return pikepdf.Permissions(
            accessibility=True,
            extract=effective.copy,
            modify_annotation=effective.annotate,
            modify_assembly=effective.assemble,
            modify_form=effective.fill_forms,
            modify_other=effective.modify,
            print_lowres=effective.print,
            print_highres=effective.print_high_quality,
        )


@dataclass(frozen=True)
class Protection:
    """The passwords and permissions of a PDF; an empty password is no password.

    Attributes:
        opening_password: the password needed to open it; None if it has one Penfold does not know.
        permissions_password: the password that allows everything; None if it has one Penfold does not know.
        allowed: what it allows without the permissions password; nothing is denied without one.
    """

    opening_password: str | None = field(default="", repr=False)
    permissions_password: str | None = field(default="", repr=False)
    allowed: Allowed = field(default_factory=Allowed)

    @property
    def is_known(self) -> bool:
        """Whether Penfold knows both passwords, as writing it needs."""
        return self.opening_password is not None and self.permissions_password is not None

    @property
    def has_opening_password(self) -> bool:
        """Whether it asks for a password to be opened."""
        return self.opening_password != ""

    @property
    def has_permissions_password(self) -> bool:
        """Whether it has a permissions password, without which its permissions do not count."""
        return self.permissions_password != ""

    @property
    def password(self) -> str:
        """What opens it: its opening password, or that of the permissions if it is the one Penfold knows."""
        return (self.permissions_password or "") if self.opening_password is None else self.opening_password

    def encryption(self) -> pikepdf.Encryption | bool:
        """How to write it: False for no protection at all.

        Without a permissions password, the opening password is written as both: an empty one would let anyone open
        the PDF with no password, as its owner.

        Raises:
            ValueError: a password is unknown.
        """
        if self.opening_password is None or self.permissions_password is None:
            message = "a protection is written only with both passwords known"
            raise ValueError(message)
        if not self.opening_password and not self.permissions_password:
            return False
        if not self.permissions_password:
            # Every permission, written out: pikepdf's defaults deny assembling.
            return pikepdf.Encryption(
                owner=self.opening_password, user=self.opening_password, R=6, allow=Allowed().permissions()
            )
        return pikepdf.Encryption(
            owner=self.permissions_password, user=self.opening_password, R=6, allow=self.allowed.permissions()
        )


def read_protection(pdf: pikepdf.Pdf, password: str) -> Protection:
    """Read the protection of a PDF opened with this password (empty if it opened without one).

    The password typed is known for what it matched; Penfold opens a PDF without a password first, so a PDF opened
    with its permissions password alone has an opening password.
    """
    if not pdf.is_encrypted:
        return Protection()
    return Protection(
        opening_password=password if pdf.user_password_matched else None,
        permissions_password=password if pdf.owner_password_matched else None,
        allowed=Allowed.of(pdf),
    )
