"""Names the user gives: a free one, and their order."""

from penfold.document.names import free_name, plain


def test_a_free_name_is_found_like_the_given_one() -> None:
    assert free_name("extracted.pdf", ["other.pdf"]) == "extracted.pdf"
    assert free_name("extracted.pdf", ["extracted.pdf", "extracted (2).pdf"]) == "extracted (3).pdf"


def test_a_free_name_keeps_any_extension_at_the_end() -> None:
    assert free_name("photo.png", ["photo.png"]) == "photo (2).png"
    assert free_name("README", ["README"]) == "README (2)"
    assert free_name(".hidden", [".hidden"]) == ".hidden (2)"


def test_plain_names_ignore_capitals_and_accents() -> None:
    assert plain("Ébano") == plain("ebano") == "ebano"
