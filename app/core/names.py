"""What people are called. Genie says it in the chat, so a name is only letters: nothing that reads
like an instruction, a link or an amount."""

import unicodedata

LONGEST = 40
_BETWEEN = " .'’-\u200c\u200d"  # the last two join letters in Hindi and other Indian scripts


def _fits(char: str) -> bool:
    return char in _BETWEEN or unicodedata.category(char)[0] in "LM"  # letters and their marks


def tidy_name(given: str) -> str:
    """A name from Google, Facebook or X, without what a name can't have here."""
    letters = "".join(char if _fits(char) else " " for char in given)
    return " ".join(letters.split())[:LONGEST].strip()


def check_name(given: str) -> str:
    """A name someone typed. ValueError if it isn't one."""
    name = " ".join(given.split())
    if not 0 < len(name) <= LONGEST or tidy_name(name) != name or not any(map(str.isalpha, name)):
        raise ValueError(f"A name has only letters, {LONGEST} at most.")
    return name


def first_name(name: str) -> str:
    """What to call them: "Asha" for "Asha Rao", and for "K. Asha" and "asha" too."""
    words = name.split()
    first = next((word for word in words if len(word.strip(".")) > 1), name)
    return first.capitalize() if first.islower() else first
