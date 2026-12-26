"""Allergies in anyone's words, turned into the labels of the dataset.

People and assistants write "shell fish", "Soy-beans", "peanut, dairy" or "I'm allergic to milk
products". All of it has to block the same dishes as the labels themselves. What we don't know is
matched against dish names, with a warning: we never claim that a dish is free of it.
"""

import difflib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

_WORDS = {
    "dairy": "dairy milk lactose",
    "gluten": "gluten wheat",
    "soy": "soy soya soybean soyabean",
    "peanut": "peanut groundnut",
    "tree_nut": "tree_nut cashew cashewnut almond walnut pistachio hazelnut pecan macadamia "
    "chestnut",
    "egg": "egg",
    "shellfish": "shellfish prawn shrimp crab lobster crayfish crustacean mollusc mollusk oyster "
    "mussel clam scallop squid calamari octopus",
}
# The same in Hindi, as people type it and as voice input writes it.
_HINDI = {
    "dairy": "doodh dudh दूध",
    "gluten": "gehu gehun गेहूं गेहूँ",
    "peanut": "moongfali mungfali moongphali mungphali मूंगफली मूँगफली",
    "tree_nut": "kaju badam akhrot pista काजू बादाम अखरोट पिस्ता",
    "egg": "anda ande अंडा अंडे",
    "shellfish": "jhinga झींगा",
}
# What a person might say -> the dataset's allergen tags.
ALLERGEN_TAGS: dict[str, tuple[str, ...]] = {
    word: (tag,)
    for group in (_WORDS, _HINDI)
    for tag, words in group.items()
    for word in words.split()
} | {"nut": ("peanut", "tree_nut"), "seafood": ("shellfish",)}
# Not a dataset tag, so these are also matched against dish names.
NAME_MATCHED = dict.fromkeys(("seafood", "fish", "finfish", "machli", "machhli", "मछली"), "fish")
# Food with an allergen in it. As an allergy it counts like the allergen. "No bread", said in a
# chat, may be just a wish, so `mentioned_allergens` doesn't look for these.
_MADE_OF = {
    "dairy": "cheese butter ghee cream curd dahi yogurt yoghurt buttermilk whey casein khoya mawa",
    "gluten": "barley rye oat spelt semolina suji sooji rava maida atta bread",
    "soy": "tofu edamame",
    "egg": "albumen albumin mayonnaise",
}
_INGREDIENTS = {word: tag for tag, words in _MADE_OF.items() for word in words.split()}
# Unless they start the name of a dish: "butter chicken", "rava upma".
_STARTS_A_DISH = {"butter", "rava"}
# Here the last word isn't the allergen.
_PHRASES = {
    "peanut butter": "peanut",
    **dict.fromkeys(("soy milk", "soya milk"), "soy"),
    **dict.fromkeys(("almond milk", "almond butter", "cashew milk", "cashew butter"), "tree_nut"),
}

_SPLIT_WORD = re.compile(
    r"\b(?:(tree|pea|ground|cashew|wal|hazel|chest)[\s_-]*(nuts?)|(shell|fin|cray)[\s_-]*(fish)"
    r"|(sea)[\s_-]*(food)|(soya?)[\s_-]*(beans?)|(butter)[\s_-]*(milk))\b"
)
_BETWEEN = re.compile(r"[^\w\s\u0900-\u0963'’-]+|\b(?:and|or|nor|aur|ya)\b|(?<!\S)(?:और|या)(?!\S)")
_WORD = re.compile(r"[\u0900-\u0963]+|[^\W_]+(?:_nuts?)?")
# Words around an allergy that aren't part of it: "no known allergies", "severe milk allergy"
_AROUND = (
    "a all allergen allergens allergic allergies allergy am an any anything avoid cereal cereals "
    "contain containing contains cow have i im intolerance intolerant is known m my n na nil no "
    "none not null of product products seed seeds severe the to trace traces with without"
)
# Close enough to one of these, a word we don't know is taken for a typing mistake.
_OFTEN_MISTYPED = (
    "dairy lactose gluten wheat peanut cashew almond walnut pistachio shellfish prawn shrimp "
    "soybean"
)


@dataclass(frozen=True)
class AllergenSet:
    tags: frozenset[str] = frozenset()
    name_terms: frozenset[str] = frozenset()
    unverified: tuple[str, ...] = ()

    @property
    def warnings(self) -> list[str]:
        return [
            f"Dishes aren't labelled for '{term}', so we can't confirm any dish is free of it. "
            "Only dishes with it in their name are hidden."
            for term in self.unverified
        ]


def lookup(word: str) -> tuple[str, tuple[str, ...]]:
    """Return the singular form of a word and its tags, if any."""
    if word not in ALLERGEN_TAGS and word not in NAME_MATCHED and word.endswith("s"):
        word = word[:-1]
    return word, ALLERGEN_TAGS.get(word, ())


def is_allergen(word: str) -> bool:
    singular, tags = lookup(word)
    return bool(tags) or singular in NAME_MATCHED


def join_split_words(text: str) -> str:
    """ "Shell fish" and "shell-fish" are "shellfish", and "treenuts" are "tree_nuts"."""

    def joined(match: re.Match[str]) -> str:
        first, second = (part for part in match.groups() if part)
        return f"tree_{second}" if first == "tree" else first + second

    return _SPLIT_WORD.sub(joined, text)


@lru_cache(maxsize=2048)
def _meant(word: str) -> tuple[str, ...]:
    """The tags of a word with a typing mistake: "penut", "shelfish"."""
    if len(word) < 5:
        return ()
    alike = [known for known in _OFTEN_MISTYPED.split() if known[0] == word[0]]
    close = difflib.get_close_matches(word, alike, n=1, cutoff=0.8)
    return ALLERGEN_TAGS[close[0]] if close else ()


def _read(words: list[str]) -> tuple[set[str], bool, bool]:
    """The tags for one allergy, whether fish is part of it, and whether we know every word."""
    if tag := _PHRASES.get(" ".join(words)):
        return {tag}, False, True
    tags: set[str] = set()
    fish, sure = False, True
    for number, word in enumerate(words):
        singular, found = lookup(word)
        made_of = _INGREDIENTS.get(word) or _INGREDIENTS.get(singular)
        if singular in _STARTS_A_DISH and number + 1 < len(words):
            made_of = None
        tags.update(found or ([made_of] if made_of else _meant(word)))
        fish = fish or singular in NAME_MATCHED
        sure = sure and bool(found or made_of or singular in NAME_MATCHED)
    return tags, fish, sure


def parse_allergens(values: Iterable[str]) -> AllergenSet:
    """Turn free-text allergies into tags and name matches. Unknown input fails closed."""
    tags: set[str] = set()
    names: set[str] = set()
    for value in values:
        # Half-width letters and the like become plain ones.
        text = unicodedata.normalize("NFKC", value).lower().strip()
        if not _WORD.search(text) and any(unicodedata.category(char) == "So" for char in text):
            names.add(text)  # an emoji
        for part in _BETWEEN.split(join_split_words(text)):
            words = [word for word in _WORD.findall(part) if word not in _AROUND.split()]
            if not words:
                continue
            found, fish, sure = _read(words)
            tags |= found
            if fish:
                names.add("fish")
            if not sure:  # "sesame", "peanut oil": use what we know, and say we can't verify
                names.add(" ".join(words).replace("_", " "))
    return AllergenSet(frozenset(tags), frozenset(names), tuple(sorted(names)))


def allergen_names(values: Iterable[str]) -> list[str]:
    """The same allergies as we keep and show them: "shell fish, sesame" is "shellfish" and
    "sesame"."""
    names = {}
    for value in values:
        found = parse_allergens([value])
        names |= dict.fromkeys([*sorted(found.tags), *found.unverified])
    return list(names)
