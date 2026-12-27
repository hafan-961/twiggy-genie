"""What someone means by the name of a dish: one we have, spelled differently, or one we don't have
but know the kind of. "Rasamalai" is a Rasmalai, and a jalebi is a sweet."""

import difflib
import re
from collections.abc import Iterable

# Dishes that no restaurant here sells, by the cuisine whose dishes come closest.
_KINDS = {
    "Desserts": (
        "barfi basundi brownie burfi cake cheesecake chikki chocolate cookie cupcake custard donut "
        "doughnut falooda gajar ghevar gujiya halwa icecream imarti jalebi jamun jilebi kaju katli "
        "kheer kulfi laddoo laddu ladoo malpua mithai modak mousse mysorepak pastry payasam peda "
        "phirni pudding rabdi rabri rasgulla rasogulla rosogolla sandesh seviyan sheera shrikhand "
        "sundae sweet tiramisu waffle"
    ),
    "South Indian": (
        "appam avial bisibele bonda dosa dosai idiyappam idli kesari paniyaram pesarattu pongal "
        "poriyal puttu rasam sambar upma uttapam uthappam vada vadai"
    ),
    "Chinese": (
        "chopsuey chowmein dimsum dumpling hakka manchow manchurian momo momos noodle noodles "
        "ramen schezwan spring sushi szechuan thukpa wonton"
    ),
    "Street Food": (
        "bhel burger chaat chaap dabeli dahi fries frankie golgappa kachori kathi misal pakoda "
        "pakora panipuri pav pizza puchka roll samosa sandwich sev shawarma tikki wrap"
    ),
    "Biryani": "biryani biriyani pulao pulav tehri",
    "Healthy": "bowl detox khichdi millet oats poke quinoa salad smoothie soup sprouts",
    "Seafood": "crab fish lobster machli pomfret prawn shrimp squid surmai",
    "North Indian": (
        "bhature bhindi chole curry dal gobi handi haleem kadhi keema kebab kofta korma kulcha "
        "makhani mutton naan nihari palak paratha poori puri rajma roti sabzi saag tandoori thali "
        "tikka"
    ),
}
_KIND_OF = {word: cuisine for cuisine, words in _KINDS.items() for word in words.split()}
# Nobody here sells drinks. Something sweet comes closer to those than a curry.
_DRINKS = "chai coffee coke cola juice lassi milkshake pepsi shake sharbat soda sprite tea"
_KIND_OF |= dict.fromkeys(_DRINKS.split(), "Desserts")
_TWO_WORDS = {"ice cream": "icecream", "mysore pak": "mysorepak", "chow mein": "chowmein"}
# How alike two names have to be, from 0 to 1. "Rasamalai" and "Rasmalai" are at 0.94.
WHOLE_NAME, ONE_WORD = 0.85, 0.84
KNOWN_WORD = 0.9  # a jalebi is no typo, but "biriyani" is a biryani


# The same food by another spelling, too far off or too short to go by how alike they look
_SPELLINGS = {
    **{"panner": "paneer", "paner": "paneer", "panir": "paneer", "idly": "idli", "idlis": "idli"},
    **{"daal": "dal", "dhal": "dal", "dahl": "dal", "dossa": "dosa", "dosai": "dosa"},
    **{"wada": "vada", "vadai": "vada", "bada": "vada", "pau": "pav", "paav": "pav"},
    **{"sambhar": "sambar", "sambhaar": "sambar", "choley": "chole", "chola": "chole"},
    **{"bhatura": "bhature", "bhaturey": "bhature", "parantha": "paratha", "prantha": "paratha"},
    **{"aaloo": "aloo", "alu": "aloo", "jamoon": "jamun", "rolls": "roll", "chiken": "chicken"},
    **{"chikan": "chicken", "chowmein": "noodles", "machurian": "manchurian"},
}


def _words(text: str) -> list[str]:
    text = text.lower()
    for two, one in _TWO_WORDS.items():
        text = text.replace(two, one)
    return re.findall(r"[a-z]+", text)


def kind_of(query: str) -> str | None:
    """The cuisine that a dish belongs to, also if no restaurant sells it."""
    # The last word says what it is: a "chocolate shawarma" is a shawarma. A "fish curry" is fish.
    words = _words(query)
    for word in (*(word for word in words if _KIND_OF.get(word) == "Seafood"), *reversed(words)):
        for form in (word, word.removesuffix("s"), word.removesuffix("es")):
            if form in _KIND_OF:
                return _KIND_OF[form]
    return None


def _sound(word: str) -> str:
    """Endings that sound alike: Whisper writes "rasmale" for a Rasmalai."""
    return re.sub(r"(?:[ae]?[iy]|ee|e)$", "i", word)


def spelled_right(query: str, names: Iterable[str]) -> str | None:
    """The query with the spelling of these dishes. None if it isn't like any of them."""
    names = sorted({name.lower() for name in names})
    first = query.lower()
    query = " ".join(_SPELLINGS.get(word, word) for word in first.split())
    joined = {"".join(_words(name)): name for name in names}
    if same := difflib.get_close_matches("".join(_words(query)), joined, n=1, cutoff=WHOLE_NAME):
        return joined[same[0]]
    known = sorted({word for name in names for word in _words(name) if len(word) > 3})
    found = []
    for word in query.lower().split():
        alike = []
        if len(word) > 4 and word.isalpha():
            cutoff = KNOWN_WORD if word in _KIND_OF else ONE_WORD
            alike = difflib.get_close_matches(word, known, n=1, cutoff=cutoff)
            if not alike and word not in _KIND_OF:
                alike = [name for name in known if _sound(name) == _sound(word)][:1]
        found += alike or [word]
    changed = " ".join(found)
    return changed if changed != " ".join(first.split()) else None
