"""Small text helpers shared by the parser stages."""

import re

# Turkish letters to ASCII, one character to one character, so match positions in the
# folded text are positions in the original text.
_FOLD = str.maketrans("çÇğĞıİöÖşŞüÜâÂîÎûÛ", "CCGGIIOOSSUUAAIIUU")


def fold(text):
    """Upper-case ASCII version of Turkish text, same length as the input.

    'Geçici Madde' -> 'GECICI MADDE'. Lets rules be written once in plain capitals.
    """
    return "".join(ch if len(ch.upper()) != 1 else ch.upper() for ch in text.translate(_FOLD))


FOOTNOTE_REF = re.compile(r"\[\d+\]")


def without_footnote_refs(text):
    return FOOTNOTE_REF.sub("", text).strip()


def letters_only(text):
    """Folded letters and digits only: for comparing titles that differ in spacing/punctuation."""
    return re.sub(r"[^A-Z0-9]", "", fold(without_footnote_refs(text)))
