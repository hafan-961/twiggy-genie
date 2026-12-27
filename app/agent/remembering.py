"""What Genie does with what it remembers: say it, forget it, and choose by it.

app/core/memory.py decides what is worth remembering, and keeps it."""

import re
from collections.abc import Iterable

from app.core import allergens, memory, rules
from app.core.memory import Fact, Told

# How to say what the profile calls "tree_nut"
_ALLERGENS = {"tree_nut": "tree nuts", "peanut": "peanuts", "egg": "eggs", "nut": "nuts"}

_ASKS = re.compile(
    r"\bwhat (?:all |else )?(?:do|did|have|can) you (?:know|remember\w*|learn\w*|noted?)"
    r"(?:(?: \w+){0,3} (?:me|my (?:tastes?|preferences?|likes))\b|\W*$)"
    r"|\bdo you (?:know|remember) (?:me\b|who i am|what i (?:like|love|hate|eat)"
    r"|my (?:tastes?|preferences?|likes|diet|allerg\w+))"
    r"|\bwhat(?:['’]?s| is| are) my (?:tastes?|preferences?|likes|diet|allerg\w+)\b"
    r"|\bwhat (?:food )?do i (?:usually )?(?:like|love|hate)\b"
    r"|\bmere baare me\w* kya\b|\bmujhe kya (?:kya )?pasand\b|मेरे बारे में क्या|मुझे क्या पसंद"
)
_FORGET = re.compile(
    r"\W*(?:(?:please|ok|okay|no|actually|genie|you can|can you|now)\W+)*"
    r"(?:forget|unlearn|stop remembering|(?:don't|do not) remember|bhool jao|भूल जाओ"
    r"|(?:remove|delete|clear|erase|wipe)(?=.*\b(?:memor(?:y|ies)|preferences?|tastes?|likes)\b))"
    r"(?!\w)(?P<what>.*)"
)
_IT = re.compile(r"\W*(?:(?:all (?:of )?)?(?:it|that|this|please|again|now)\W*)*")
_ALL = re.compile(r"\b(?:everything|all|sab)\b|सब")
# Then it is about them for sure, and not about the cart.
_ABOUT_THEM = re.compile(
    r"\b(?:me|memor(?:y|ies)|preferences?|tastes?|likes?|love|hate|prefer|told|said)\b"
    r"|\bi(?:['’]?m| am)\b|\bwhat (?:you|i)\b"
)
_ON_DIET = re.compile(r"\b(?:veg|jain|diet|shakahari)|वेज|शाकाहारी|जैन")
_ON_SPICE = re.compile(r"\b(?:spic|mild|bland|te+kh|tikh|mirch)|तीख|मिर्च")
_ALSO_WANTS = re.compile(r"\b(?:show|get|give|order|add|want|suggest|bring)\b")

# The words of someone who only talks about what they like. Any other word may be part of a wish,
# so then the model has to read it.
TELLING = (
    "a absolutely actually all allergic allergies allergy also always am an and any anything are "
    "at avoid big bland btw but by can cannot cant crazy digest dish dishes dislike do don dont "
    "eat eating either enjoy especially ever every everything extremely fan fav favorite "
    "favorites favourite favourites fond food foods free generally genie hate have hello hey "
    "hi hot i intolerance intolerant is it jain just kind kinds like lot lots "
    "love m meat mild mostly much my namaste never no non nor not of or person "
    "prefer pure really remember s severe severely so spice spices spicy stand strict strictly "
    "stuff super t that the things time to too totally usually ve veg vegan vegetarian "
    "vegetarians veggie very way with "
    # "mujhe paneer bahut pasand hai", "main shakahari hoon"
    "accha achha aur bahut bhi ek h hai hain he hoon hu hun ka kam ke kha khana khata khati ki "
    "lagta lagte lagti lekin magar mai main mein mera mere mirch mirchi muje mujhe mujhko nahi "
    "nahin nai par pasand se shakahari teekha tikha ya zyada "
    "और का की के खाता खाती खाना जैन तीखा नहीं नही पसंद पर बहुत भी मुझे मेरा मेरी मेरे मैं या लेकिन "
    "वेजिटेरियन शाकाहारी से हूँ हूं है हैं एलर्जी"
)


def asks_what_we_know(message: str) -> bool:
    return bool(_ASKS.search(" ".join(message.lower().split())))


# The same for what they don't want in this chat: "avoid soy food", "hi, no non veg please"
_SETTLING = (
    "a actually all also and any anything are avoid be but can cant contain containing contains "
    "could dish dishes do does don dont eat everything except exclude food foods for free from "
    "genie get give has have having hello hey hi hide i im in is it item items just keep kindly "
    "leave like looking m me my must need never no non nonveg not nothing now of ok okay only or "
    "order out please pls plz product products really related see should show skip some strictly "
    "stuff suggest t that the thing things to today us want with without you "
    "aur bhai bhi bina chahiye dal dalna dalo de dena dikhana dikhao do hai hun hoon hu ka ke "
    "khana khata khate khati ki ko kuch mai main mat mein muje mujhe na nahi nahin sab "
    "wala wale wali ya meat veg vegan vegetarian vegetarians veggie"
)


def only_rules_out(message: str) -> bool:
    """ "Avoid soy food", "I don't need vegan food": a limit for this chat, and nothing else."""
    text = message.lower().replace("’", "'")
    asks = "?" in text or re.match(r"\W*(?:does|do you|is|are|why|what|which)\b", text)
    if asks or memory.read(message) or rules.wants_nonveg(message):
        return False
    no_meat = rules.refuses_nonveg(text)
    if rules.split_nonveg(text)[1] and not no_meat:  # "avoid vegan and show non veg"
        return False
    said = rules.mentioned_allergens(message)
    if not (said or no_meat or rules.refuses_vegan(text)):
        return False
    rest = re.sub(r"\bvegan\b", " ", rules.split_nonveg(text)[0])
    if re.search(r"\bveg", rest) or re.search(r"[^\x00-\x7f]", text):
        return False
    words = set(re.findall(r"[a-z_]+", allergens.join_split_words(text)))
    foods = {word for word in words if rules.is_allergen(word)}
    # "Soy food but no dairy" asks for one of them.
    known = {allergens.lookup(word)[0] for word in foods} <= set(said)
    return known and words - foods <= {*_SETTLING.split(), "allergic", "allergy"}


def ruled_out(message: str) -> str:
    """What to say to that."""
    parts = []
    if said := rules.mentioned_allergens(message):
        vegan = rules.wants_vegan(message)
        said = [name for name in said if not (vegan and name in rules.VEGAN_AVOIDS)]
        said += ["dairy", "egg"] if vegan else []
        parts.append(f"In this chat I'll leave out every dish with {' or '.join(_named(said))}.")
    if rules.refuses_nonveg(message):
        parts.append("In this chat I'll show you only vegetarian dishes.")
    if rules.refuses_vegan(message):
        parts.append("Okay, it doesn't have to be vegan.")
    return " ".join(parts)


def allowed(allergens: Iterable[str], in_profile: Iterable[str], diet: str | None) -> str:
    """What to say when they take that back."""
    in_profile, parts = sorted(in_profile), []
    if free := [name for name in allergens if name not in in_profile]:
        names = " or ".join(_named(free))
        parts.append(f"Okay, dishes with {names} can show up in this chat again.")
    if diet:
        parts.append(f"Okay, it doesn't have to be {rules.DIET_NAMES[diet]}.")
    if in_profile:
        names = " or ".join(_named(in_profile))
        parts.append(f"Your profile says no {names}, so I still leave that out.")
        parts.append("You can change it there.")
    return " ".join(parts)


def only_tells(message: str) -> bool:
    """ "I love paneer", and nothing that they want now."""
    told, text = memory.read(message), message.lower()
    if "?" in message or not told:
        return False
    # In "Chinese food, I'm allergic to soy" and "veg food, I love dosa", the first is a wish.
    kinds = {fact.kind for fact in told.facts}
    if _ON_DIET.search(text) and not ("diet" in kinds or told.eats_everything):
        return False
    if _ON_SPICE.search(text) and "spice" not in kinds:
        return False
    about = {word for fact in told.facts for word in fact.value.split()}
    others = memory.food_words(text) - about
    if any(not memory.avoids([food]) <= set(told.avoid) for food in others):
        return False
    words = set(re.findall(r"[a-z]+|[\u0900-\u0963]+", text)) - set(TELLING.split())
    return all(memory.food_words(word) or rules.is_allergen(word) for word in words)


# --- saying it ---


def _named(allergens: Iterable[str]) -> list[str]:
    return [_ALLERGENS.get(name, name) for name in allergens]


def noted(new: Told) -> str:
    """What to say about something new. An allergy changes the profile, so we say that plainly."""
    parts = []
    if new.facts:
        parts.append(f"I'll remember that {memory.in_words(new.facts)}.")
    if new.eats_everything:
        parts.append("I'll remember that you eat everything.")
    if new.avoid:
        parts.append(
            f"From now on I'll leave out every dish with {' or '.join(_named(new.avoid))}. "
            "I've added that to your profile."
        )
    return " ".join(parts)


def known(told: Told) -> str:
    """What to say if they tell us what we know already."""
    parts = [memory.in_words(told.facts)] if told.facts else []
    parts += [f"you avoid {memory.and_(_named(told.avoid))}"] if told.avoid else []
    return f"Yes, I remember: {memory.and_(parts)}." if parts else ""


def all_we_know(facts: Iterable[Fact], limits: dict, usual: str, habits: Iterable[str] = ()) -> str:
    """`limits` are the ones of the profile, as the cart has them."""
    facts = list(facts)
    diet = next((fact.value for fact in facts if fact.kind == "diet"), limits["diet"])
    lines = [
        "You have no special diet." if diet == "nonveg" else f"You're {rules.DIET_NAMES[diet]}."
    ]
    if limits["allergens"]:
        lines.append(f"You avoid {memory.and_(_named(limits['allergens']))}.")
    if limits["default_budget"]:
        lines.append(f"Your budget is Rs {limits['default_budget']}.")
    if usual:
        lines.append(f"Your usual is {usual}.")
    if habits := list(habits):
        lines.append(f"You often order {memory.and_(habits)}.")
    if tastes := [fact for fact in facts if fact.kind != "diet"]:
        lines.append(f"{memory.as_sentence(tastes)}.")
        ending = 'If that changes, tell me, or say "forget everything".'
    else:
        ending = 'Tell me what you like, such as "I love paneer", and I\'ll remember it.'
    return "\n".join([*lines, ending])


# --- forgetting it ---


def to_forget(
    message: str, facts: Iterable[Fact], just_learned: Iterable[Fact], in_cart: Iterable[str]
) -> list[Fact] | None:
    """Which of the facts a message takes back. None if it isn't about what we remember: "forget
    the limit" is about this order, and "forget the naan" about the naan in the cart."""
    text = " ".join(message.lower().replace("’", "'").split())
    text = re.sub(r"^(sab kuch|सब कुछ) (bhool jao|भूल जाओ)", r"\2 \1", text)
    match = _FORGET.fullmatch(text)
    if not match or rules.limits_taken_back(text) or _ALSO_WANTS.search(match["what"]):
        return None
    what, facts, in_cart = match["what"], list(facts), " ".join(in_cart).lower()
    if _IT.fullmatch(what):
        learned = set(just_learned)
        return [fact for fact in facts if fact in learned] or None
    about_them = _ABOUT_THEM.search(what)
    found = [fact for fact in facts if _is_about(what, fact)]
    if in_cart and not about_them and (not found or _ALL.search(what) or _in(in_cart, found)):
        return None
    if found or memory.food_words(what):
        return found
    return facts if _ALL.search(what) or about_them else None


def _in(names: str, facts: Iterable[Fact]) -> bool:
    return any(word in names for fact in facts for word in fact.value.split())


def _is_about(text: str, fact: Fact) -> bool:
    if fact.kind == "diet":
        return bool(_ON_DIET.search(text))
    if fact.kind == "spice":
        return bool(_ON_SPICE.search(text))
    return bool(set(fact.value.split()) & memory.food_words(text))


# --- choosing by it ---


def that_count(facts: Iterable[Fact], request: dict) -> list[Fact]:
    """Without a dislike for what they ask for now. They know best."""
    named = memory.food_words(" ".join([*request["dishes"], request["cuisine"] or ""]))
    return [
        fact
        for fact in facts
        if not (fact.kind == "dislikes" and set(fact.value.split()) <= named)
        and not (fact.kind == "spice" and request["spice"])
    ]


def _is_called(value: str, dish: dict) -> bool:
    text = f"{dish['name']} {dish['cuisine']}".lower()
    return all(re.search(rf"\b{word.removesuffix('s')}s?\b", text) for word in value.split())


def _is_liked(fact: Fact, dish: dict) -> bool:
    if fact.kind == "spice":
        spice = dish["spice_level"]
        return spice >= rules.SPICY if fact.value == "spicy" else spice <= rules.MILD
    return fact.kind == "likes" and _is_called(fact.value, dish)


def _is_disliked(fact: Fact, dish: dict) -> bool:
    if fact == Fact("spice", "mild"):
        return dish["spice_level"] >= rules.SPICY
    return fact.kind == "dislikes" and _is_called(fact.value, dish)


def liking(facts: Iterable[Fact], dish: dict) -> int:
    """How well a dish goes with their taste. 0 if they never said a thing about it."""
    facts = list(facts)
    if any(_is_disliked(fact, dish) for fact in facts):
        return -1
    return sum(_is_liked(fact, dish) for fact in facts)


def without_disliked(facts: Iterable[Fact], dishes: list[dict]) -> list[dict]:
    """Unless there is nothing else. It is a taste, not an allergy."""
    facts = list(facts)
    return [dish for dish in dishes if liking(facts, dish) >= 0] or dishes


def why_these(facts: Iterable[Fact], dishes: list[dict]) -> str:
    """ "You like paneer and spicy food", if that is why these dishes come first."""
    liked = [fact for fact in facts if any(_is_liked(fact, dish) for dish in dishes)]
    return memory.as_sentence(liked[-3:])


def for_the_model(facts: Iterable[Fact]) -> dict[str, list[str]]:
    tastes: dict[str, list[str]] = {}
    for fact in facts:
        if fact.kind != "diet":  # which is one of the limits
            tastes.setdefault(fact.kind, []).append(fact.value)
    return tastes
