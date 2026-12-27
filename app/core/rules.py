"""Safety rules: diet, allergens, city and opening state.

Every path that shows or orders a dish goes through `block_reason`, so the
rules hold for Genie, the REST API and any direct MCP client alike.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from app.core.allergens import AllergenSet, is_allergen, join_split_words, lookup
from app.core.allergens import parse_allergens as parse_allergens
from app.core.errors import AppError
from app.core.schemas import MAX_RUPEES

INDIA = ZoneInfo("Asia/Kolkata")

DIETS = ("veg", "jain", "eggetarian", "nonveg")

# Out of 5
SPICY = 4  # and more
MILD = 2  # and less

# Orders strictly above this need a second, explicit confirmation.
HIGH_VALUE_LIMIT = 2000
CONFIRM_HIGH_VALUE = "confirm_high_value"
CONFIRM_OVER_BUDGET = "confirm_over_budget"
DIET_ALIASES = {"vegetarian": "veg", "non-veg": "nonveg", "non_veg": "nonveg"}

_LETTER = r"[a-z_\u0900-\u0963]"  # Latin or Hindi
# "no peanuts or cashews", "without dairy", "allergic to soy": what follows the trigger.
_BEFORE = re.compile(
    r"\b(?:(?:no|don'?t|do not) (?:need|want)(?: of| for)?(?! to\b)"
    r"|no|without|avoid|allergic to|allergy to|(?:can'?t|cannot|can not) (?:eat|have|take)"
    r"|(?:don'?t|do not|never) eat|bina|allergy hai)\b|बिना "
)
# "gluten free", "dairy-free", "peanut allergy": the word before the trigger.
_AFTER = re.compile(r"\b([a-z_]+)[- ](?:free|allergy|allergies|intolerant|intolerance)\b")
# "moongfali aur doodh se allergy hai", "anda mat dalna", "doodh ke bina": the words before.
_AFTER_HINDI = re.compile(
    r" (?:se (?:mujhe |muje |bhi )*allerg|ki allergy|ke (?:bina|bagair)|mat |"
    r"nahin? (?:kha|chahiye|dal|daal|ho)|से (?:मुझे |भी )*एलर्जी|की एलर्जी|के बिना|मत |"
    r"नहीं (?:खा|चाहिए|डाल))"
)
# "I don't have a nut allergy", "I'm not allergic to milk", with all that follows it
_NO_ALLERGY = re.compile(
    r"\b(?:(?:don['’]?t|do not) have|have no|no known)(?: (?!but\b)\w+){0,3}? allerg(?:y|ies)\b"
    r"(?: to [^.;!?]*?(?=\bbut\b|[.;!?]|$))?"
    r"|\b(?:not|no longer)(?: really| actually| at all)? (?:allergic|intolerant)\b"
    r"(?: to [^.;!?]*?(?=\bbut\b|[.;!?]|$))?"
)
_JOINERS = ("and", "or", "nor", "any", "the", "aur", "ya", "bhi", "और", "या", "भी")
# Vegan is vegetarian without these. Restaurants label no dish as vegan, but they do label them.
VEGAN_AVOIDS = frozenset(("dairy", "egg"))
_VEGAN = re.compile(r"\b(?P<non>non[\s-]*)?vegan\b")
_MONEY_LIMIT = re.compile(
    r"\b(?:under|below|within|less than|max(?:imum)?(?: of)?)\s*(?:rs\.?|₹|inr)?\s*"
    r"(\d{2,6})\b(?!\s*(?:min|km|cal|hour))"
)
# "300 ke andar", "300 rupaye tak". In "30 minute ke andar" the number isn't next to it.
_MONEY_LIMIT_HINDI = re.compile(
    r"(?<!\d)(\d{2,6})\s*(?:rs\.?|₹|rup[a-z]+|रु\S*)?\s*"
    r"(?:ke (?:andar|neeche|niche)|se kam|tak\b|के अंदर|से कम|तक)"
)


def mentioned_allergens(text: str) -> list[str]:
    """Allergies plainly stated in a message. A backstop for the model, so it errs towards
    blocking: only words we recognise count."""
    # Phones write "can’t" with their own kind of apostrophe.
    vegan = wants_vegan(text)  # before the commas go: "no, vegan"
    text = _NO_ALLERGY.sub(".", " ".join(text.lower().split()))
    text = " ".join(text.replace(",", " ").replace("’", "'").split())
    text = join_split_words(text)
    found = {match.group(1).replace(" ", "_") for match in _AFTER.finditer(text)}
    found |= VEGAN_AVOIDS if vegan else set()
    lists = [re.findall(rf"{_LETTER}+|[.;!?]", text[m.end() :]) for m in _BEFORE.finditer(text)]
    lists += [reversed(text[: m.start()].split()) for m in _AFTER_HINDI.finditer(text)]
    for words in lists:
        for word in words:
            if word in _JOINERS:
                continue
            if not is_allergen(word):
                break
            found.add(word)
    return sorted({lookup(word)[0] for word in found if is_allergen(word)})


def wants_vegan(text: str) -> bool:
    """ "Vegan food", or "nothing non-vegan". Not "I don't need vegan food"."""
    text = _plain(text)
    return any(bool(m["non"]) == _turned_down(text, m) for m in _VEGAN.finditer(text))


def refuses_vegan(text: str) -> bool:
    """ "I don't need vegan food": so it may have dairy and egg in it."""
    said = any(not m["non"] for m in _VEGAN.finditer(text.lower()))
    return said and not wants_vegan(text)


def stated_limit(text: str) -> int | None:
    """The rupee limit in "under 300". Times and distances don't count."""
    text = text.lower().replace(",", "")
    match = _MONEY_LIMIT.search(text) or _MONEY_LIMIT_HINDI.search(text)
    return int(match.group(1)) if match else None


_NO_MATTER = r"(?:(?:does|do|is)(?: not|n['’]?t)|no) (?:an? )?(?:matter|issue|problem|bar)"
_FORGET = r"(?:forget|ignore|remove|drop)(?: about)?(?: the| my)?"


def _lifts(what: str, *others: str) -> re.Pattern[str]:
    """ "Price doesn't matter", "no price limit", "forget the limit"."""
    limit = rf"(?:(?:{what}) )?limits?"
    phrases = (rf"(?:{what}) {_NO_MATTER}", f"no {limit}", f"{_FORGET} (?:{limit}|{what})", *others)
    return re.compile(rf"(?<!\w)(?:{'|'.join(phrases)})(?!\w)")


LIFTS_LIMIT = {
    "max_total": _lifts(
        "price|cost|budget|money",
        r"(?:any|whatever|koi bhi)(?: the)? (?:price|cost|budget|daam|rate)",
        r"koi (?:price |budget )?limit nahin?|कोई लिमिट नहीं|कोई भी (?:दाम|कीमत|रेट|प्राइस)",
    ),
    "max_eta_minutes": _lifts(
        "time", "no (?:hurry|rush)", r"koi (?:time )?limit nahin?|कोई लिमिट नहीं|koi jaldi nahin?"
    ),
}


def limits_taken_back(text: str) -> set[str]:
    """Limits that no longer count: "any price is fine", "time doesn't matter", "no limit".
    Only plain words lift a limit. A model's guess is not enough."""
    text = " ".join(text.lower().split())
    return {limit for limit, words in LIFTS_LIMIT.items() if words.search(text)}


# "non veg", "Non-Vegetarian", "nonvej", or simply "meat". Not "non-vegan".
_NONVEG = re.compile(
    r"\bnon[\s-]*ve[gj](?!an\b)\w*|\bmeat\b|\bmansahari\b|नॉन[\s-]*वेज|मांसाहारी",
    re.IGNORECASE,
)
# These may turn it around: "no non veg", "anything but non veg". In Hindi they come after it.
_MAYBE_NOT = re.compile(
    r"\b(?:no|not|never|without|avoid|except|but|hate|stop|bina|(?:do|does|ca|wo|is|are|would|should|could)n['’]?t)\b"
)
_MAYBE_NOT_HINDI = re.compile(r"\s*(?:\S+\s+){0,2}(?:nahin?|mat|नहीं|नही|मत)(?!\S)")


def split_nonveg(text: str) -> tuple[str, bool]:
    """A search without the word "non-veg", and whether it was there."""
    rest, found = _NONVEG.subn(" ", text)
    return (" ".join(rest.split()), True) if found else (text, False)


# What may stand between "don't" and "non veg". Any other word may change the meaning: "don't you
# have non veg?", "don't show me veg, only non veg".
_REFUSED_BEFORE = re.compile(
    r"\b(?:no|not|never|nothing|without|avoid(?:ing)?|skip|exclude|leave out|hide|stop|hate"
    r"|(?:anything|everything|all) (?:but|except)|except|allergic to|cannot"
    r"|(?:do|does|did|ca|wo|is|are)n?['’]?t|do not|bina)"
    r"(?: (?:a|all|an|any|be|been|eat|eating|for|get|give|have|having|in|like|looking|me|my|need"
    r"|of|order|really|see|serve|show|showing|some|suggest|take|that|the|to|us|want|with))* $"
)
_REFUSED_AFTER = re.compile(
    r"\s*(?:(?:food|khana|wala|wali|items?|dish(?:es)?|खाना) )?"
    r"(?:(?:ke )?bina\b|के बिना|(?:nahin?|mat|नहीं|नही|मत)"
    r"(?:(?: (?:chahiye|khan[ai]|kha\w+|dikha\w*|dal\w*|de\w*|do|चाहिए|खा\S*|दिखा\S*|दे\S*))+"
    r"(?: (?:hai|hun|hu|hoon|है|हूँ|हूं))?)?\s*(?:[,.;!?\n]|$))"
)
_VEG_FOOD = re.compile(r"\bveg(?:etarian)?\b(?=(?: (?:food|dish(?:es)?|items?|khana))?\W*$)")


def _plain(text: str) -> str:
    return text.lower().replace("’", "'")


def _turned_down(text: str, said: re.Match[str]) -> bool:
    """Whether the words around it refuse it: "avoid non veg", "non veg nahi chahiye"."""
    before = re.split(r"[,.;:!?\n]", text[: said.start()])[-1]
    return bool(_REFUSED_BEFORE.search(before) or _REFUSED_AFTER.match(text[said.end() :]))


def refuses_nonveg(text: str) -> bool:
    """ "Avoid non veg", "no meat please": they want vegetarian food. A question doesn't say so."""
    text = _plain(text)
    if "?" in text or re.match(r"\s*(?:why|is|are|what|which|how|do you|don'?t you)\b", text):
        return False
    return any(_turned_down(text, said) for said in _NONVEG.finditer(text))


def _refuses_veg(text: str) -> bool:
    """ "I don't want veg food". Not "no veg biryani", which is a dish."""
    said = _VEG_FOOD.search(text)
    return bool(said and "?" not in text and _turned_down(text, said))


def is_a_diet(word: str) -> bool:
    """ "Non veg" or "vegan": models have taken these for an allergy."""
    rest = split_nonveg(word.replace("_", " "))[0]
    return not rest or bool(
        re.fullmatch(r"\W*(?:non\W*)?(?:veg|vegan|vegetarian|jain)\W*", rest.lower())
    )


def wants_nonveg(text: str) -> bool:
    """Whether a message plainly asks for non-veg food. A model may see only the "veg" in that.
    "No non veg" and "veg and non veg" don't count: what those mean is for the model to say."""
    text = _plain(text)
    if not _NONVEG.search(text) and _refuses_veg(text):
        return True
    if re.search(r"\bveg(?:etarian)?\b", split_nonveg(text)[0]):
        return False
    for part in re.split(r"[,.;:!?\n]", text):
        said = _NONVEG.search(part)
        if said and not (
            _MAYBE_NOT.search(part[: said.start()])
            or _MAYBE_NOT_HINDI.match(part[said.end() :])
            or _turned_down(part, said)
        ):
            return True
    return False


def normalize_diet(value: str) -> str:
    key = value.strip().lower()
    diet = DIET_ALIASES.get(key, key)
    if diet not in DIETS:
        raise AppError("INVALID_INPUT", f"diet must be one of: {', '.join(DIETS)}.")
    return diet


DIET_NAMES = {
    "veg": "vegetarian",
    "jain": "Jain",
    "eggetarian": "eggetarian",
    "nonveg": "non-vegetarian",
}


def diet_allows(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return veg_type in ("veg", "egg")
    if diet == "veg":
        return veg_type == "veg"
    if diet == "jain":
        return veg_type == "veg" and jain_friendly
    return False  # an unknown diet allows nothing


def dish_kind(name: str) -> str:
    """The data lists some dishes in several versions: "Jeera Rice (Large)" is a "Jeera Rice"."""
    return name.split(" (")[0]


def allergen_hits(allergens: AllergenSet, dish_name: str, dish_tags: Iterable[str]) -> list[str]:
    name = dish_name.lower()
    hits = allergens.tags & set(dish_tags)
    return sorted(hits | {term for term in allergens.name_terms if term in name})


def within_hours(open_hours: str, now: datetime) -> bool:
    """`open_hours` looks like "18:00-02:00" and is in India time; it may cross midnight."""
    start, end = (time.fromisoformat(part) for part in open_hours.split("-"))
    current = now.astimezone(INDIA).time()
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def next_change(open_hours: str, now: datetime) -> datetime:
    """When the restaurant closes if it's within its hours now, or else when it opens."""
    start, end = (time.fromisoformat(part) for part in open_hours.split("-"))
    here = now.astimezone(INDIA)
    target = end if within_hours(open_hours, here) else start
    change = datetime.combine(here.date(), target, INDIA)
    return change if change > here else change + timedelta(days=1)


def clock(at: datetime) -> str:
    """ "10 am" or "6:30 pm", in India."""
    here = at.astimezone(INDIA)
    minutes = f":{here:%M}" if here.minute else ""
    return f"{here.hour % 12 or 12}{minutes} {'am' if here.hour < 12 else 'pm'}"


def order_limit(asked: int | None, budget: int | None) -> int | None:
    """What an order may cost without asking: the profile's budget, or a lower limit given for this
    order. MAX_RUPEES for this order means they chose to have none."""
    given = [limit for limit in (asked, budget) if limit is not None]
    return None if asked == MAX_RUPEES or not given else min(given)


def check_order_limit(before: int, total: int, asked: int | None, budget: int | None) -> None:
    """Refuse a change that takes the cart over the limit. Taking dishes out is always allowed."""
    limit = order_limit(asked, budget)
    if limit is not None and total > limit and total > before:
        raise AppError("LIMIT_EXCEEDED", f"This would make Rs {total}. Your limit is Rs {limit}.")


class RestaurantLike(Protocol):
    name: str
    city: str
    is_open: bool
    open_hours: str


class DishLike(Protocol):
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]


def is_taking_orders(
    restaurant: RestaurantLike, *, enforce_hours: bool = False, now: datetime | None = None
) -> bool:
    if not restaurant.is_open:
        return False
    return not enforce_hours or within_hours(restaurant.open_hours, now or datetime.now(INDIA))


def how_closed(
    restaurant: RestaurantLike, *, enforce_hours: bool = False, now: datetime | None = None
) -> str:
    """ "Dosa Hub 7 is closed until 10 am". One that is switched off has no time to open at."""
    if not (enforce_hours and restaurant.is_open):
        return f"{restaurant.name} is closed right now"
    opens = next_change(restaurant.open_hours, now or datetime.now(INDIA))
    return f"{restaurant.name} is closed until {clock(opens)}"


@dataclass(frozen=True)
class Diner:
    """The person's limits: profile plus anything extra they asked to avoid."""

    diet: str
    allergens: AllergenSet
    city: str
    lat: float
    lng: float


def food_block_reason(diner: Diner, dish: DishLike) -> AppError | None:
    """Would this dish harm the diner or break their diet?"""
    if hits := allergen_hits(diner.allergens, dish.name, dish.allergens):
        return AppError(
            "ALLERGEN_BLOCKED", f"{dish.name} contains {', '.join(hits)}. Choose another dish."
        )
    if not diet_allows(diner.diet, dish.veg_type, dish.jain_friendly):
        return AppError(
            "DIET_BLOCKED", f"{dish.name} is not allowed on a {diner.diet} diet. Choose another."
        )
    return None


def block_reason(
    diner: Diner,
    restaurant: RestaurantLike,
    dish: DishLike,
    *,
    enforce_hours: bool = False,
    now: datetime | None = None,
) -> AppError | None:
    """Why this dish can't be ordered, or None if it can."""
    if error := food_block_reason(diner, dish):
        return error
    if restaurant.city != diner.city:
        return AppError(
            "OTHER_CITY",
            f"{restaurant.name} is in {restaurant.city}; you can order only in {diner.city}.",
        )
    if not is_taking_orders(restaurant, enforce_hours=enforce_hours, now=now):
        closed = how_closed(restaurant, enforce_hours=enforce_hours, now=now)
        return AppError("RESTAURANT_CLOSED", f"{closed}. Choose another.")
    return None


def check_request_limit(total: int, max_total: int | None) -> None:
    """A limit the user gave for this order ("under 300") is never exceeded."""
    if max_total is not None and total > max_total:
        raise AppError(
            "OVER_MAX_TOTAL",
            f"The total is Rs {total}, over your limit of Rs {max_total}. "
            "Remove items or choose cheaper ones.",
        )


def required_confirmations(total: int, default_budget: int | None) -> list[str]:
    """Extra flags place_order needs, on top of the confirmation id."""
    required = []
    if total > HIGH_VALUE_LIMIT:
        required.append(CONFIRM_HIGH_VALUE)
    if default_budget is not None and total > default_budget:
        required.append(CONFIRM_OVER_BUDGET)
    return required
