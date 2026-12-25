"""What code can tell from a message's words, without asking a model."""

import difflib
import re

from app.core import rules

# Only these place an order. "yes, but make it two" is an edit, not a yes.
YES = {
    "yes",
    "y",
    "yeah",
    "yep",
    "yup",
    "sure",
    "yes please",
    "confirm",
    "confirmed",
    "yes confirm",
    "confirm order",
    "confirm the order",
    "place it",
    "place order",
    "place the order",
    "yes place it",
    "yes place the order",
    "go ahead",
    "yes go ahead",
    "order it",
    "yes order it",
    "do it",
    # Hinglish, and Hindi as voice input writes it
    "haan",
    "haa",
    "han",
    "haan ji",
    "han ji",
    "ji haan",
    "ji han",
    "bilkul",
    "kar do",
    "haan kar do",
    "order kar do",
    "haan order kar do",
    "confirm kar do",
    "हाँ",
    "हां",
    "हाँ जी",
    "हां जी",
    "जी हाँ",
    "जी हां",
    "कर दो",
    "हाँ कर दो",
    "हां कर दो",
    "ऑर्डर कर दो",
}
# A plain no changes nothing, so it needs no model either. "no, make it two" is an edit.
NO = {
    *("no", "n", "nope", "nah", "no thanks", "no thank you", "not yet", "no not yet", "not now"),
    *("nahi", "nahin", "nahi chahiye", "rehne do", "nahi rehne do", "abhi nahi", "mat karo"),
    *("नहीं", "नही", "नहीं चाहिए", "रहने दो", "नहीं रहने दो", "अभी नहीं", "मत करो"),
}
# What the web app's "Review order" button says, so that it needs no model.
CHECKOUT = {
    *("checkout", "check out", "checkout please", "go to checkout", "proceed to checkout"),
    *("review order", "review my order", "review the order"),
}
# A message made of only these doesn't say what they want to eat, as in "get me something good".
# Models disagree about whether that is enough to go on.
SAYS_NOTHING = (
    "a am an anything bit can could d deliver delicious eat feel feeling food for genie get give "
    "good great hello hey hi hungry i in is just like looking m me meal my need nice now of ok "
    "order please really s so some something starving tasty the to today us very want we with "
    "would you yummy "
    # Hinglish: "bhook lagi hai, kuch accha khila do"
    "accha acha achha badhiya bahut bhai bhook bhookh chahiye de dena dijiye do hai hoon hu hun "
    "hume humko ka karna karo ke khana khane khila khilao ki ko kuch kuchh lag laga lagi lao "
    "mangao mangwa mangwao mast mera mujhe muje rahi sa se yaar zara"
)


def _plain(message: str) -> str:
    return " ".join(re.sub(r"[^a-z\u0900-\u0963]+", " ", message.lower()).split())


def is_yes(message: str) -> bool:
    return _plain(message) in YES


def is_yes_to_an_order(message: str) -> bool:
    """ "Place it", or "confirm": a yes, but not to "would you like something else?"."""
    return is_yes(message) and bool(re.search("confirm|order|place|ऑर्डर", message.lower()))


def is_no(message: str) -> bool:
    return _plain(message) in NO


# "Hi", "hello again", "good morning, Genie". Not "hi, get me a dosa".
_GREETING = re.compile(
    r"\W*(?:(?:hi+|hel+o+|hey+a?|yo|namaste|namaskar|good\W+(?:morning|afternoon|evening)"
    r"|नमस्ते|नमस्कार|हैलो|हेलो|हाय)(?:\W+(?:there|again|genie|ji|bhai|जी|भाई))*\W*)+",
    re.IGNORECASE,
)


def is_greeting(message: str) -> bool:
    return bool(_GREETING.fullmatch(message))


def is_vague(message: str) -> bool:
    words = re.findall(r"[^\W\d_]+", message.lower())  # letters of any script
    return bool(words) and set(words) <= set(SAYS_NOTHING.split())


# "I've added the dosa", "It has been swapped", "Removed the naan": claims about the cart.
_DONE = r"(?:added|put|swapped|replaced|removed|updated|changed|ordered|placed)\b"
_SOON = r"(?: also| just| now| already)*"
_CLAIM = re.compile(
    rf"\bi(?:['’]ve| have)?{_SOON} {_DONE}"
    rf"|\b(?:has|have){_SOON} been {_DONE}"
    rf"|(?:^|[.!?]\s+){_DONE}"
    r"|\bnow in your cart\b"
    # "maine add kar diya hai", "daal diya", "हटा दिया"
    r"|\b(?:add|order|place|swap|remove|update|change|daal|dal|hata|badal|nikaal|nikal) "
    r"(?:kar |ho )?(?:diya|diye|di|liya|gaya|gayi|gaye)\b"
    r"|(?:जोड़|डाल|हटा|बदल|निकाल|कर) (?:दिया|दिए|दी|लिया)",
    re.IGNORECASE,
)


def claims_a_change(text: str) -> bool:
    return bool(_CLAIM.search(text))


# "How much would two of those be?" is not "make it two". "How about two?" is.
_QUESTION = re.compile(
    r"^\W*(?:(?:and|so|ok|okay)\W+)?(?:how (?:much|many|long|spicy)|does|what(?:['’]s| is))\b"
    r"|\bkitn[aei]\b|कितन",
    re.IGNORECASE,
)


def is_question(message: str) -> bool:
    return bool(_QUESTION.search(message))


# "the best rated restaurant" is a description, but models have taken it for a name.
_DESCRIPTION = re.compile(
    r"(?:(?:a|any|best|cheapest|closest|famous|fastest|good|highest|me|near|nearby|nearest|one"
    r"|place|popular|rated|rating|rest\w+|some|the|top|your)\W*)+",
    re.IGNORECASE,
)


def is_a_name(restaurant: str) -> bool:
    return not _DESCRIPTION.fullmatch(restaurant.strip())


_ELSEWHERE = {
    *("all", "another", "different", "else", "everything", "other", "others"),
    *("aur", "doosra", "doosre", "dusra", "dusre", "और", "दूसरा", "दूसरे"),
}


# Models have taken "dish under 200" or "nice dish" for the name of a dish. Nobody sells one.
_NO_DISH = {
    *SAYS_NOTHING.split(),
    *("any", "below", "best", "budget", "cheap", "dish", "dishes", "item", "items", "less", "max"),
    *("maximum", "one", "option", "options", "rs", "rupees", "than", "top", "under", "within"),
}


def names_a_dish(dish: str) -> bool:
    return not set(re.findall(r"[^\W\d_]+", dish.lower())) <= _NO_DISH


def asks_to_see(message: str) -> bool:
    """ "Find me one nice dish": they want to choose, not to have one put in the cart."""
    return bool(
        re.match(r"\W*(?:please |can you )?(?:find|show|suggest|recommend)\b", message.lower())
    )


def asks_for_restaurants(message: str) -> bool:
    return bool(re.search(r"\brest\w+s\b", message.lower()))  # however they spell it


def asks_for_everything(message: str) -> bool:
    """ "Show me everything", "the menu": what they wanted to see before no longer counts."""
    return bool(re.search(r"\b(?:all|everything|men[ue]\w*|sab)\b|मेनू|मेन्यू", message.lower()))


def looks_elsewhere(message: str) -> bool:
    """ "What else is there?", but not "what else do they have?": that is the place we're at."""
    words = set(message.lower().replace("?", " ").split())
    return asks_for_restaurants(message) or bool(
        words & _ELSEWHERE and not words & {"they", "their"}
    )


def says_instead(message: str) -> bool:
    """ "My usual instead", or "swap it for my usual": not next to what is in the cart."""
    words = r"\b(?:instead|replace|swap)\b|(?:ki jagah|ke badle)\b|की जगह|के बदले"
    return bool(re.search(words, message.lower()))


def mentions(text: str, dish: str) -> bool:
    """Whether a text has a word of the dish, however it is spelled. We have the names of dishes in
    English, so with Hindi letters we can't tell, and assume that it does."""
    if re.search(r"[\u0900-\u0963]", text):
        return True
    said = re.findall(r"[a-z0-9]+", text.lower())
    words = dish.lower().split()
    return any(difflib.get_close_matches(word, said, n=1, cutoff=0.75) for word in words)


def leaves_open(message: str) -> bool:
    """ "A dosa or an idli", or "an idli if there's no dosa": they don't want all of them."""
    words = r"\b(?:or|either|whichever|if|else|otherwise|ya|agar|warna)\b"
    hindi = r"(?<!\S)(?:या|अगर|वरना)(?!\S)"  # whole words: "क्या" is another one
    return bool(re.search(f"{words}|{hindi}", message.lower()))


def _without_lifted_limits(message: str) -> str:
    rest = " ".join(message.lower().split())
    for words in rules.LIFTS_LIMIT.values():
        rest = words.sub(" ", rest)
    return rest


def only_lifts_limits(message: str) -> bool:
    """ "No limit", or "any price is fine", and nothing about food."""
    said = set(re.findall(r"[^\W\d_]+", _without_lifted_limits(message)))
    return bool(rules.limits_taken_back(message)) and said <= _FILLER


def is_checkout(message: str) -> bool:
    """ "Checkout", or "checkout, no limit" for an order over the limit they gave."""
    return _plain(_without_lifted_limits(message)) in CHECKOUT


# Asks for the places themselves, to choose one before a dish.
RESTAURANT_LIST = {
    *("restaurants", "show restaurants", "show me restaurants", "show the restaurants"),
    *("show me the restaurants", "list restaurants", "restaurants near me", "nearby restaurants"),
}


def wants_restaurant_list(message: str) -> bool:
    return _plain(message) in RESTAURANT_LIST


def picked_place(message: str, names: list[str]) -> str | None:
    """The restaurant a short answer takes from the list just shown: "2", or its name."""
    if not names:
        return None
    said = _plain(message)
    for name in names:
        if said in {_plain(f"{before}{name}") for before in ("", "show the menu of ", "menu of ")}:
            return name
    number = None if is_yes(message) else choice(message, len(names))
    return None if number is None else names[number]


# "any", "you choose", "ok suggest one": take the first of the dishes we offered.
_LEAVES_IT_TO_US = {
    *("any", "anyone", "anythin", "anything", "anyting", "bhi", "choice", "choose", "decide"),
    *("pick", "recommend", "suggest", "surprise", "up", "whatever", "whichever"),
}
_FILLER = {*SAYS_NOTHING.split(), "fine", "one", "option", "works", "your"}
# "2", "no. 2", "the second one", "dusra wala". Not "two", which may be how many.
_ORDINALS = {
    **dict.fromkeys(("first", "pehla", "pehli", "पहला", "पहली"), 1),
    **dict.fromkeys(("second", "doosra", "doosri", "dusra", "dusri", "दूसरा", "दूसरी"), 2),
    **dict.fromkeys(("third", "teesra", "teesri", "tisra", "tisri", "तीसरा", "तीसरी"), 3),
    **{"fourth": 4, "fifth": 5},
}
_CHOICE = re.compile(
    r"(?:(?:add|dish|get|item|no|number|ok|okay|option|order|take|the)\W+|#)*"
    rf"(?P<number>\d{{1,2}}|{'|'.join(_ORDINALS)})(?:st|nd|rd|th)?"
    r"(?:\W+(?:one|option|please|wala|wali|वाला|वाली))*\W*"
)


def choice(message: str, count: int) -> int | None:
    """Which of `count` numbered options a short answer takes, starting at 0."""
    words = set(re.findall(r"[^\W\d_]+", message.lower()))
    if is_yes(message) or (words & _LEAVES_IT_TO_US and words <= _LEAVES_IT_TO_US | _FILLER):
        return 0
    match = _CHOICE.fullmatch(message.strip().lower())
    if not match or count < 2:
        return None
    number = _ORDINALS.get(match["number"]) or int(match["number"])
    return number - 1 if 1 <= number <= count else None
