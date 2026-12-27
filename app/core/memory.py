"""What Genie remembers about someone from one chat to the next.

People say it themselves, in plain words: "I love paneer", "I don't like mushrooms", "I'm
vegetarian". Genie chooses by it, but these are tastes, so they are no reason to refuse a dish.

An allergy is different. It goes into the profile, where it counts for every assistant, and only
the profile page can take it out again.

Only words decide, not a model. And only words for food are kept, never a sentence, so nobody can
leave an instruction here for the model to read later.
"""

import difflib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import cart, rules
from app.db.models import Memory, User
from app.db.session import Sessions

MOST_KEPT = 30  # for each user. Then the oldest one goes.
ONLY_ONE = ("spice", "diet")  # a new one replaces the old
OPPOSITE = {"likes": "dislikes", "dislikes": "likes"}


@dataclass(frozen=True)
class Fact:
    kind: str  # likes, dislikes, spice or diet
    value: str


def _diet_in(facts: Iterable[Fact]) -> str | None:
    return next((fact.value for fact in facts if fact.kind == "diet"), None)


@dataclass(frozen=True)
class Told:
    """What a message says about the person who wrote it."""

    facts: tuple[Fact, ...] = ()
    avoid: tuple[str, ...] = ()  # allergens, for the profile
    eats_everything: bool = False  # "I'm not vegetarian any more"
    eats_eggs: bool = False  # "vegetarian, but I eat eggs"

    def __bool__(self) -> bool:
        return bool(self.facts or self.avoid or self.eats_everything)

    @property
    def diet(self) -> str | None:
        return _diet_in(self.facts)


# --- reading a message ---

_FOODS = (
    # The dishes and cuisines of our restaurants
    "aloo paratha bhel puri butter chicken chettinad kathi roll chilli paneer chocolate brownie "
    "chole bhature crab masala dabeli dal makhani egg biryani fried rice fish fry fruit custard "
    "grilled gulab jamun hyderabadi idli sambar jeera kadai kung pao lemon dosa medu vada millet "
    "khichdi mutton mysore tikka salad pani pav bhaji peanut chikki prawn curry quinoa rasmalai "
    "rava upma rogan josh schezwan sprouts chaat dum hakka noodles manchurian thali "
    "chinese desserts healthy north south indian seafood street "
    # Other food that people have an opinion on
    "almond apple avocado bacon banana beans beef beetroot bhindi bread brinjal broccoli burger "
    "cabbage cake capsicum carrot cashew cauliflower cheese chickpea chutney cinnamon coconut "
    "coffee coriander corn cream cucumber curd dhokla garlic ghee ginger gravy halwa honey "
    "italian jaggery jalebi kebab kheer kofta korma kulcha lamb lassi lentil mango mayonnaise "
    "mint momo mushroom mustard naan nuts olive onion orange pasta peas pepper pickle pineapple "
    "pizza pork potato pudding pumpkin punjabi raita rajma ramen roti saffron samosa sandwich "
    "shawarma soup spinach strawberry sushi tamarind tandoori tea tofu tomato vanilla vinegar "
    "walnut yogurt "
    # and that some can't have
    "barley besan celery clam gelatin kiwi lobster maida melon oats oyster rye salmon sesame squid "
    "til tuna yeast"
)
FOODS = frozenset(_FOODS.split())
# The same by another name, also in Hindi
_ALSO = {
    **{"aubergine": "brinjal", "baingan": "brinjal", "eggplant": "brinjal", "okra": "bhindi"},
    **{"gobi": "cauliflower", "cilantro": "coriander", "dhania": "coriander", "dahi": "curd"},
    **{
        "palak": "spinach",
        "pyaz": "onion",
        "pyaaz": "onion",
        "lehsun": "garlic",
        "adrak": "ginger",
    },
    **{"murgh": "chicken", "chawal": "rice", "anda": "egg", "machli": "fish", "aam": "mango"},
    **{"dessert": "desserts", "sweet": "desserts", "sweets": "desserts", "mithai": "desserts"},
    **{"meetha": "desserts", "light": "healthy", "tamatar": "tomato", "aaloo": "aloo"},
    **{"पनीर": "paneer", "मशरूम": "mushroom", "चिकन": "chicken", "डोसा": "dosa", "प्याज": "onion"},
    **{"बिरयानी": "biryani", "लहसुन": "garlic", "मीठा": "desserts", "बैंगन": "brinjal"},
    **{"भिंडी": "bhindi", "नूडल्स": "noodles", "चावल": "rice", "मछली": "fish", "अंडा": "egg"},
}
# "You like Chinese food", but "you like paneer"
_PLACES = {"chinese", "italian", "north", "south", "indian", "punjabi", "hyderabadi", "chettinad"}
_WITH_FOOD = {*_PLACES, "healthy", "street", "fried", "grilled", "tandoori", "schezwan"}

# "I'm vegetarian today" is about today, and "if I'm allergic" isn't a fact.
_FOR_NOW = re.compile(
    r"\b(?:today|tonight|right now|this time|for now|at the moment|this week|aaj|abhi|i[su]+ baar"
    r"|if|agar)\b|आज|अभी|अगर|इस बार"
)
# "I don't eat meat on Tuesdays" isn't for every day.
_SOMETIMES = re.compile(
    r"\bon (?:\w+ )?(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|\bevery ?(?:day|night|time)\b"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)days\b|\bdaily\b|\bduring\b|\bthis month\b"
    r"|\b(?:somwar|mangalwar|budhwar|guruwar|shukrawar|shaniwar|ravivar) ko\b"
)
_EATS_EGGS = re.compile(
    r"\bi (?:do |can |also |still )*(?:eat|have|like|love) (?:\w+ )?eggs?\b"
    r"|\beggs? (?:is|are) (?:fine|ok|okay|allowed)\b|\b(?:except|plus|with) eggs?\b"
    r"|\b(?:anda|ande|egg|eggs) (?:kha|chal)t[aei]\b"
)
_OFTEN = (
    r"(?:(?:really|also|absolutely|just|usually|always|generally|normally|mostly|personally|still"
    r"|actually|do|simply|totally|too|kind of|sort of) )*"
)
# Not "I like the first one", which is an answer, nor "I'd like a dosa", which is an order.
_NOT_THIS = r"(?! (?:the|this|that|these|those|it|them|your|how|when|where|what|you)\b)"
_LIKES = re.compile(
    rf"(?<!do )\bi {_OFTEN}(?:love|like|prefer|enjoy|adore){_NOT_THIS}\b"
    r"|\bmy (?:all[- ]time )?fav(?:ou?rites?|s)?(?: \w+){0,2} (?:is|are)\b"
    r"|\bi['’]?(?: a)?m (?:a (?:big |huge )?fan of|fond of|crazy about|obsessed with)\b"
)
_LIKED = re.compile(r"\b(?:is|are) my (?:all[- ]time )?fav(?:ou?rites?|s)?\b")  # said before it
_DISLIKES = re.compile(
    rf"\b(?:i|and|but) {_OFTEN}(?:hate|dislike|can['’]?t stand|cannot stand|avoid){_NOT_THIS}\b"
    rf"|\bi {_OFTEN}(?:don['’]?t|do not|never) (?:(?:really|much|usually|ever|even) )*"
    rf"(?:like|love|enjoy|eat|care for){_NOT_THIS}\b"
    r"|\bi(?:['’]?m| am) not (?:a (?:big |huge )?fan of|fond of|into)\b"
    r"|\bnever (?:give|show|suggest|recommend|offer|add)(?: me)?\b"
    r"|\bremember\b[^.;!?]*?\b(?:no|without|avoid)\b"
)
_HINDI_TASTE = re.compile(r"\bpasand\b|पसंद|\bach+h?[aei] lagt[aei]\b")
_HINDI_NOT = re.compile(r"\bnahi+n?\b|\bnai\b|नहीं|नही")
_MILD = re.compile(
    r"\b(?:mild|bland)\b|कम तीखा"
    r"|\b(?:less|low|not(?: too| very| so)?|kam|minimal) (?:spic\w*|te+kh\w*|mirch\w*)\b"
)
_SPICY = re.compile(
    r"\b(?:spic(?:y|e|es|ier)|te+kha|te+khi|tikha|mirchi?|chatpat\w*)\b|तीखा|मसालेदार"
)
_ALLERGIC = re.compile(
    r"\bi(?:['’]?m| am)(?: \w+){0,2} (?:allergic|intolerant)\b"
    r"|\bi(?:['’]?ve| have)(?: got)?(?: \w+){0,3} allerg(?:y|ies)\b"
    r"|\bi (?:can['’]?t|cannot|can not|don['’]?t|do not|never) (?:ever )?(?:eat|drink)\b"
    r"|\bi (?:can['’]?t|cannot|can not) (?:have|take|digest)\b"
    r"|\bmy (?:\w+ ){1,2}allerg(?:y|ies)\b"
    r"|\bremember\b[^.;!?]*?\b(?:no|without|avoid|allerg\w+)\b"
    r"|\b(?:mujhe|muje|mujhko|mereko|mere ko)\b.*\ballerg|\ballergy hai mujhe\b"
    r"|\bmain?\b.*\bnahi+n? (?:kha|pee|pi)t[aie]\b|मुझे.*एलर्जी|मैं.*नहीं (?:खा|पी)त"
)
# Also for food that isn't one of the usual allergens: "I'm allergic to mushrooms"
_ALLERGIC_TO = re.compile(
    r"\b(?:(?:allergic|allergy|intolerant) to|(?:can't|cannot|can not) (?:eat|have|digest)"
    r"(?! (?:the|this|that|these|those)\b))\b(.*)"
)
_TOO_HOT = re.compile(r"\bi (?:can't|cannot|can not) (?:eat|handle|have|stand|take|tolerate)\b")
_NOT_ALLERGIC = re.compile(
    r"\bnot (?:\w+ )?allergic\b|\bno (?:\w+ )?allerg|\bdon['’]?t have (?:\w+ ){0,3}allerg"
    r"|\bno longer\b|\bany ?more\b|\ballergy nahi|एलर्जी नहीं"
)
_IS = r"(?:(?:a|an|also|now|pure|strictly|strict|fully|totally|completely|proud) )*"
_MY_DIET = re.compile(
    rf"\bi(?:['’]?m| am) {_IS}(?P<diet>veg(?:etarian|gie)?|jain|vegan)\b"
    r"|\bi (?:don['’]?t|do not|never|can['’]?t|cannot) eat (?:any )?(?:meat|non[\s-]*veg\w*)\b"
    r"|\bmain? (?:(?:pure|ek|bhi) )*(?P<hindi>veg(?:etarian)?|shakahari|jain) (?:hu|hoon|hun)\b"
    r"|मैं (?:\S+ )?(?P<nagari>शाकाहारी|वेजिटेरियन|जैन)"
)
_NO_DIET = re.compile(
    r"\bi(?:['’]?m| am) (?:not|no longer) (?:a )?(?:pure )?(?:veg|jain)"
    r"|\bi (?:also |now |do )*eat (?:non[\s-]*veg\w*|meat|everything)\b"
)


def _food(word: str) -> str | None:
    """The food a word stands for, in one spelling: "mushrooms" and "mushrom" are "mushroom"."""
    for form in (word, word.removesuffix("s"), f"{word}s"):
        if form in FOODS or form in _ALSO:
            return _ALSO.get(form, form)
    if len(word) < 5:
        return None
    # "Price" isn't "rice": people get the first letter right.
    alike = [food for food in FOODS if food[0] == word[0]]
    return next(iter(difflib.get_close_matches(word, alike, n=1, cutoff=0.8)), None)


# What follows these is about something else: "I love dosa, so show me one".
_ENDS = re.compile(
    r" (?:but|so|because|since|when|with|for|from|at|as|if|than|though|especially|please|while|not"
    r"|get|show|order|add|give|what|which|can|could|is|are|who|i|me|you|we|my (?!food|dal|rice))\b"
)


def food_words(text: str) -> set[str]:
    """All words for food in a text, in the spelling we keep them in."""
    words = re.findall(r"[a-z]+|[\u0900-\u0963]+", text.lower())
    return {part for word in words if (food := _food(word)) for part in food.split()}


def _foods(text: str) -> list[str]:
    """The foods of a list such as "paneer tikka, dosa and mushrooms"."""
    text = _ENDS.split(f" {text} ", maxsplit=1)[0]
    found = []
    for part in re.split(r",|&|\+| (?:and|or|nor|aur|ya|और|या) ", text):
        words = re.findall(r"[a-z]+|[\u0900-\u0963]+", part)
        names = [food for word in words if (food := _food(word))]
        if names:
            found.append(" ".join(dict.fromkeys(names[:4])))
    return found


def _taste(kind: str, text: str) -> list[Fact]:
    likes = kind == "likes"
    spice = "mild" if _MILD.search(text) else "spicy" if _SPICY.search(text) else None
    if spice and not likes:  # "I don't like spicy biryani" is nothing against biryani
        return [Fact("spice", "mild" if spice == "spicy" else "spicy")]
    foods = [Fact(kind, food) for food in _foods(text)]
    return [Fact("spice", spice), *foods] if spice else foods


def _tastes(sentence: str) -> list[Fact]:
    if _HINDI_TASTE.search(sentence):  # "mujhe paneer pasand hai, mushroom nahi"
        if "?" in sentence or re.search(r"\bkya\b|क्या", sentence):
            return []
        parts = re.split(r",| (?:lekin|par|magar|but|लेकिन|पर) ", sentence)
        return [
            fact
            for part in parts
            for fact in _taste("dislikes" if _HINDI_NOT.search(part) else "likes", part)
        ]
    said = [(m, "dislikes") for m in _DISLIKES.finditer(sentence)]
    said += [(m, "likes") for m in _LIKES.finditer(sentence)]
    said.sort(key=lambda pair: pair[0].start())
    facts = []
    for number, (match, kind) in enumerate(said):
        end = said[number + 1][0].start() if number + 1 < len(said) else len(sentence)
        facts += _taste(kind, sentence[match.end() : end])
    if match := _LIKED.search(sentence):
        facts += _taste("likes", sentence[: match.start()])
    if _TOO_HOT.search(sentence) and _SPICY.search(sentence):
        facts.append(Fact("spice", "mild"))
    return facts


def _diet(sentence: str) -> str | None:
    if not (match := _MY_DIET.search(sentence)):
        return None
    word = match["diet"] or match["hindi"] or match["nagari"] or ""
    return "jain" if word in ("jain", "जैन") else "veg"


# Around the food in "I can't eat raw onions at all"
_AROUND_FOOD = {
    *("a", "all", "also", "and", "any", "anything", "at", "either", "ever", "cooked", "my", "nor"),
    *("or", "please", "raw", "sorry", "the", "with"),
}


def _only_foods(text: str) -> bool:
    """ "Mushrooms or brinjal", not "a heavy dinner, maybe a salad" nor "biryani every day"."""

    def is_food(word: str) -> bool:
        forms = (word, word.removesuffix("s"), f"{word}s")
        known = any(form in FOODS or form in _ALSO for form in forms)
        typo = len(word) > 5 and difflib.get_close_matches(word, FOODS, n=1, cutoff=0.88)
        return known or bool(typo) or rules.is_allergen(word)

    words = re.findall(r"\w+", text)
    return all(word in _AROUND_FOOD or is_food(word) for word in words)


def _allergies(sentence: str) -> set[str]:
    if not _ALLERGIC.search(sentence) or _NOT_ALLERGIC.search(sentence):
        return set()
    known, others = rules.mentioned_allergens(sentence), []
    if match := _ALLERGIC_TO.search(rules.join_split_words(sentence)):
        said = _ENDS.split(f" {match[1]} ", maxsplit=1)[0]
        known += [word for word in re.findall(r"\w+", said) if rules.is_allergen(word)]
        is_allergy = re.search(r"\b(?:allergic|allergy|intolerant) to\b", sentence)
        others = _foods(said) if is_allergy or _only_foods(match[1]) else []
    # "Cheese" is "dairy", but restaurants have no label for "mushroom".
    return avoids(known).union(*(rules.parse_allergens([food]).tags or {food} for food in others))


def read(message: str) -> Told:
    """What a message says about the person who wrote it, now and from now on."""
    text = " ".join(message.lower().replace("’", "'").split())
    facts: list[Fact] = []
    avoid: set[str] = set()
    eats_everything = False
    for sentence in re.split(r"[.;!\n]+|(?<=\?)", text):
        if _FOR_NOW.search(sentence):
            continue
        if _SOMETIMES.search(sentence) and "allerg" not in sentence:
            continue
        avoid |= _allergies(sentence)
        if diet := _diet(sentence):
            facts.append(Fact("diet", diet))
            avoid |= rules.VEGAN_AVOIDS if "vegan" in sentence else set()
        eats_everything = eats_everything or bool(_NO_DIET.search(sentence))
        facts += _tastes(sentence)
    # "I don't eat eggs": the profile has a place for that, so it isn't a taste as well.
    kept = [f for f in facts if not (f.kind == "dislikes" and avoids([f.value]) & avoid)]
    veg = any(fact == Fact("diet", "veg") for fact in kept)
    eats_eggs = veg and "egg" not in avoid and bool(_EATS_EGGS.search(text))
    if eats_eggs:  # it's what they eat, not a dish they like
        kept = [fact for fact in kept if fact.value != "egg"]
    return Told(tuple(dict.fromkeys(kept)), tuple(sorted(avoid)), eats_everything, eats_eggs)


def avoids(words: Iterable[str]) -> set[str]:
    """Allergies as the profile has them: "cashew" is "tree_nut"."""
    found = rules.parse_allergens(words)
    return {*found.tags, *found.name_terms}


# --- keeping it ---


def _is_new_diet(fact: Fact, profile_diet: str) -> bool:
    """A stricter diet than the profile's. That one always counts, so there is no need for less."""
    if fact.value == "jain":
        return profile_diet != "jain"
    return profile_diet not in ("veg", "jain")


async def load(session: AsyncSession, user_id: int) -> list[Memory]:
    found = await session.scalars(
        select(Memory).where(Memory.user_id == user_id).order_by(Memory.id)
    )
    return list(found)


async def keep(session: AsyncSession, user_id: int, told: Told) -> Told:
    """Remember it. Returns only what we didn't know yet."""
    # Locked, so that two chats at once can't each keep one of the two tastes that exclude another.
    user = await session.get_one(User, user_id, with_for_update=True)
    known = await load(session, user_id)
    have = {fact_of(memory) for memory in known}
    new = [
        fact
        for fact in told.facts
        if fact not in have and (fact.kind != "diet" or _is_new_diet(fact, user.diet))
    ]
    replaced = {Fact(OPPOSITE[fact.kind], fact.value) for fact in new if fact.kind in OPPOSITE}
    kinds = {fact.kind for fact in new if fact.kind in ONLY_ONE}
    if told.eats_everything:
        kinds.add("diet")
    old = [m for m in known if m.kind in kinds or fact_of(m) in replaced]
    left = [memory for memory in known if memory not in old]
    old += left[: max(0, len(left) + len(new) - MOST_KEPT)]
    await _delete(session, user_id, [memory.id for memory in old])
    session.add_all(Memory(user_id=user_id, kind=f.kind, value=f.value) for f in new)

    more = sorted(set(told.avoid) - avoids(user.allergens))
    if more:
        user.allergens = [*user.allergens, *more]
    await session.flush()
    lifted = told.eats_everything and any(memory.kind == "diet" for memory in old)
    return Told(tuple(new), tuple(more), lifted)


async def _delete(session: AsyncSession, user_id: int, ids: list[int]) -> None:
    if ids:
        await session.execute(delete(Memory).where(Memory.user_id == user_id, Memory.id.in_(ids)))


async def forget(session: AsyncSession, user_id: int, memory_id: int | None = None) -> None:
    """One of them, or all."""
    which = [Memory.user_id == user_id]
    if memory_id is not None:
        which.append(Memory.id == memory_id)
    await session.execute(delete(Memory).where(*which))


# --- saying it ---


def and_(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def _as_food(fact: Fact) -> str:
    if fact.kind == "spice":
        return f"{fact.value} food"
    words = fact.value.split()
    name = " ".join(word.capitalize() if word in _PLACES else word for word in words)
    return f"{name} food" if set(words) <= _WITH_FOOD else name


def in_words(facts: Iterable[Fact]) -> str:
    """ "you're vegetarian, you like paneer and spicy food and you don't like mushroom"."""
    facts = list(facts)
    parts = [f"you're {rules.DIET_NAMES[fact.value]}" for fact in facts if fact.kind == "diet"]
    if likes := [_as_food(fact) for fact in facts if fact.kind in ("likes", "spice")]:
        parts.append(f"you like {and_(likes)}")
    if dislikes := [_as_food(fact) for fact in facts if fact.kind == "dislikes"]:
        parts.append(f"you don't like {and_(dislikes)}")
    return and_(parts) if parts else ""


def as_sentence(facts: Iterable[Fact]) -> str:
    words = in_words(facts)
    return words[:1].upper() + words[1:]


def fact_of(memory: Memory) -> Fact:
    return Fact(memory.kind, memory.value)


class Memories:
    """One user's memories, for the length of a chat turn. Genie gets this instead of the
    database."""

    def __init__(
        self,
        sessions: Sessions,
        user_id: int,
        known: list[Memory],
        habits: Iterable[str] = (),
    ):
        self._sessions, self._user_id = sessions, user_id
        self.habits = tuple(habits)  # the dishes they order often. Not said, so nothing to forget
        self.facts = tuple(map(fact_of, known))

    @property
    def diet(self) -> str | None:
        return _diet_in(self.facts)

    async def learn(self, told: Told) -> Told:
        """Returns only what we didn't know yet."""
        async with self._sessions() as session, session.begin():
            new = await keep(session, self._user_id, told)
            known = await load(session, self._user_id)
        self.facts = tuple(map(fact_of, known))
        return new

    async def allow_again(self, allergens: Iterable[str]) -> set[str]:
        """Stop leaving these out in the chat. Returns the ones that the profile still rules out."""
        return await cart.allow_again(self._sessions, self._user_id, allergens)

    async def forget(self, facts: Iterable[Fact]) -> None:
        gone = set(facts)
        async with self._sessions() as session, session.begin():
            known = await load(session, self._user_id)
            ids = [memory.id for memory in known if fact_of(memory) in gone]
            await _delete(session, self._user_id, ids)
        self.facts = tuple(fact for fact in self.facts if fact not in gone)
