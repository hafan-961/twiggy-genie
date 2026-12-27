"""Messages that ask for something to suit a moment: "breakfast ideas", "what's good for this
weather?", "barish mein kya khau?". Read without a model, and only if we know every word: in "hot
and sour soup" and "cold coffee" the weather isn't meant, and "a dosa for breakfast" is a dosa.
"""

import re
from dataclasses import dataclass

from app.agent.plainly import _FAST, _LIMIT

NOW = "now"  # whatever suits this moment
WEATHER = "weather"  # the weather there is

_VERY = r"(?:so |very |really |too |quite |super |pretty )?"
_IT_IS = r"(?:it s |it is |its )"
_WHEN = r"(?:day|days|weather|evening|night|afternoon|morning|season)"
_NOW = r"(?:outside|out|today|now)"  # but "something hot today" is hot food
_IN = r"(?:mein|me|main|mei|में|ke liye|ke mausam|के लिए|के मौसम)"
_IS = r"(?:hai|है|ho rahi|हो रही|lag rahi|लग रही|pad rahi|पड़ रही)"
_BAHUT = r"(?:bahut |bohot |बहुत |itni |इतनी )?"

# What is said, and what it stands for. The first that fits counts, so the clearest come first.
_SAID = [
    (re.compile(rf"(?<!\S)(?:{words})(?!\S)"), occasion)
    for words, occasion in (
        (
            rf"{_IT_IS}?(?:raining|pouring)(?: {_NOW})?"
            rf"|(?:the )?(?:rainy|monsoon|rains?)(?: {_WHEN})?"
            r"|(?:is |इस )?(?:ba+ri+sh|barsa+t|बारिश|बरसात)",
            "rainy",
        ),
        (
            rf"{_IT_IS}{_VERY}(?:hot|sweltering)(?: {_WHEN}| {_NOW})?|hot {_WHEN}|(?:this|the) heat"
            rf"|(?:the )?summer(?: {_WHEN})?|(?:is |इस )?{_BAHUT}(?:garmi|गर्मी)(?= {_IN}| {_IS})",
            "hot",
        ),
        (
            rf"{_IT_IS}{_VERY}(?:cold|chilly|freezing)(?: {_WHEN}| {_NOW})?|(?:cold|chilly) {_WHEN}"
            rf"|(?:the )?winter(?: {_WHEN})?"
            rf"|(?:is |इस )?{_BAHUT}(?:thand|sardi|ठंड|सर्दी)(?= {_IN}| {_IS})",
            "cold",
        ),
        (r"late night|midnight|late at night|der raat|देर रात", "night"),
        (r"breakfast|brunch|na+sht[ae]|नाश्त[ाे]", "morning"),
        (r"lunch|lunchtime|dopahar(?: ke khane| ka khana)?|दोपहर(?: के खाने| का खाना)?", "lunch"),
        (r"dinner|supper|raat ke khane|raat ka khana|रात के खाने|रात का खाना", "dinner"),
        (r"snacks?|snack time|tea ?time|स्नैक्स", "snack"),
        (
            r"(?:this|the|such|today s|current|a) (?:kind of |sort of )?weather|weather"
            r"|(?:aaj ke |is |aise |आज के |इस |ऐसे )?(?:mausam|मौसम)",
            WEATHER,
        ),
        (r"this time of (?:the )?day|right now|at this (?:hour|time)|is waqt|इस समय", NOW),
    )
]
# Next to one of those they only say when it is for.
_ALSO = re.compile(
    r"(?<!\S)(?:(?:this|the|a|in the|late) )?(?:morning|afternoon|evening|night|tonight|today|aaj|"
    r"abhi|subah|sha+m|raat|now|आज|अभी|सुबह|शाम|रात)(?!\S)"
)
_GOOD_DAY = re.compile(r"^(?:good (?:morning|afternoon|evening)|gm)(?!\S)")
# They want something to eat. "Is it raining?" and "what's the weather?" don't say so.
_WANTS_FOOD = re.compile(
    r"(?<!\S)(?:something|anything|some|food|eat|(?:can|should) (?:i|we) have|what (?:s|is) "
    r"(?:good|best|nice)|dish|dishes|ideas?|options?|suggest\w* "
    r"|recommend\w*|(?:good|best|nice|great|perfect) (?:for|in|on|with)|goes|go (?:well )?with"
    r"|kuch+|kha\w+|कुछ|खा\S*|खिला\S*)(?!\S)"
)
# A meal or a snack is something to eat by itself.
_MEALS = {"morning", "lunch", "dinner", "snack"}
_FILLER_WORDS = (
    "a an and any anything are best can could dish dishes do eat eating feel feeling food for "
    "genie get give go goes good great have hello help hey hi i idea ideas in is like looking m "
    "me menu need nice of ok okay on option options perfect please pls plz recommend "
    "recommendation recommendations s shall should show so some something suggest suggestion "
    "suggestions tasty the there to try want we well what whats which with would you your accha "
    "acha achha acche achhe bahar bata batao bhai chahiye de dena dijiye dikha dikhao do hai "
    "hain ho hum humko ka kar karo ke khaaye khana khane khau khaun khaye khayein khayen khila "
    "khilao ki ko koi kuch kuchh kya lag laga lagi liye mai main me mein mujhe muje pad raha "
    "rahi sa se toh to yaar अच्छा अच्छी अच्छे कर करो का की के को कुछ क्या खाऊँ खाऊं खाएँ खाएं "
    "खाना खाने खिला खिलाओ चाहिए जो दिखा दिखाओ दीजिए दे दो बता बताओ बाहर मुझे में मैं रहा रही लग "
    "लगी लिए से है हैं हो हम "
)
_FILLER = frozenset(_FILLER_WORDS.split())
# "Something warm for a rainy day", "something cold for a hot day": the lists are made for that.
_GOES_WITH = {
    "hot": {"cold", "cool", "chilled", "refreshing", "light", "thanda", "ठंडा"},
    "night": {"light"},
    "cold": {"hot", "warm", "warming", "garam", "गरम"},
    "rainy": {"hot", "warm", "crispy", "garam", "गरम"},
}  # fmt: skip
_DIETS = {"veg": "veg", "vegetarian": "veg", "jain": "jain", "वेज": "veg", "जैन": "jain"}


@dataclass(frozen=True)
class Asked:
    occasion: str  # of app/core/moment.py, or NOW or WEATHER
    diet: str | None = None
    max_eta_minutes: int | None = None


def read(message: str) -> Asked | None:
    """None if it asks for something else, or for more than that."""
    if len(message) > 200:
        return None
    text = message.lower().replace("₹", " rs ")
    text = " ".join(re.sub(r"[^a-z0-9\u0900-\u0963]+", " ", text).split())
    text = _GOOD_DAY.sub("", text)
    minutes = _FAST.search(text)
    text = _LIMIT.sub(" ", _FAST.sub(" ", text))
    said, rest = [], text
    for pattern, stands_for in _SAID:
        if pattern.search(rest):
            said.append(stands_for)
            rest = pattern.sub(" ", rest)
    if not said or not (_MEALS & set(said) or _WANTS_FOOD.search(text)):
        return None
    occasion = said[0]
    words = set(_ALSO.sub(" ", rest).split())
    diets = {_DIETS[word] for word in words & _DIETS.keys()}
    if len(diets) > 1 or words - _FILLER - _DIETS.keys() - _GOES_WITH.get(occasion, set()):
        return None
    return Asked(occasion, next(iter(diets), None), int(minutes[1]) if minutes else None)
