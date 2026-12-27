"""Genie's answers in Hindi or Hinglish, for someone who writes or speaks it.

The chat itself runs in English: what it remembers, compares and checks. Only what leaves it is
turned into Hindi here, sentence by sentence, and hinglish.py puts that into English letters. Code
writes most of the sentences, so most of them have a rule: exact, free, and no wait. What is left,
such as words of a model, goes to a model once per turn. Names, prices, times and allergens stay
as they are. A sentence that can't be turned for sure stays in English.
"""

import asyncio
import logging
import re
from collections.abc import Callable, Iterable

from langchain_core.messages import HumanMessage, SystemMessage

from app.agent import prompts
from app.agent.hinglish import in_latin, is_foreign, is_ours, language_of
from app.agent.llm import Model, Usage
from app.agent.tools import REPLY

logger = logging.getLogger(__name__)

TRANSLATE_SECONDS = 4  # then it stays in English
_LETTERS = re.compile(r"[\u0900-\u0963\u0971-\u097f]")  # without "।", which other scripts share

# These say too little to change the language of a chat: "2", "ok", and what the buttons send.
_SHORT = re.compile(
    r"\W*(?:[\W\d]*|hai|yes|no|ok(?:ay)?|yes please|menu|cancel|checkout(?:, no limit)?|no limit"
    r"|show more|show the menu of .+)\W*",
    re.IGNORECASE,
)


def is_hindi(text: str) -> bool:
    return bool(_LETTERS.search(text))


def language_to_use(message: str, earlier: Iterable[str]) -> str:
    """The language of this message. If it has none of its own, that of the latest one that does.
    `earlier`: what they said before, the latest last."""
    for said in (message, *reversed(list(earlier))):
        if re.fullmatch(r"\W*h[uy]\W*", said.lower()):  # "hi", typed in a hurry
            continue
        if is_foreign(said):  # we don't speak it
            return "English"
        if not _SHORT.fullmatch(said) and (language := language_of(said)):
            return language
    return "English"


# --- words inside sentences ---

_DIETS = {
    **{"vegetarian": "शाकाहारी", "jain": "जैन", "eggetarian": "एगेटेरियन"},
    **{"non-vegetarian": "मांसाहारी", "veg": "शाकाहारी", "nonveg": "मांसाहारी"},
}
_STATUS = {
    **{"PLACED": "दिया जा चुका है", "ACCEPTED": "रेस्टोरेंट ने स्वीकार कर लिया है"},
    **{"PREPARING": "बन रहा है", "OUT_FOR_DELIVERY": "रास्ते में है"},
    **{"DELIVERED": "पहुँच चुका है", "CANCELLED": "रद्द हो चुका है"},
}
_FIRST = {"cheapest": "सबसे सस्ता", "fastest": "सबसे जल्दी वाला", "best rated": "सबसे अच्छी रेटिंग वाला"}
_KINDS = {"spicy": "तीखी", "mild": "कम तीखी", "non-veg": "नॉन-वेज"}
_SPICY = {"spicy": "तीखा", "mild": "कम तीखा"}
_CUISINES = {
    **{"biryani": "बिरयानी", "chinese": "चाइनीज़", "desserts": "मिठाई", "dessert": "मिठाई"},
    **{"healthy": "हेल्दी", "north indian": "नॉर्थ इंडियन", "south indian": "साउथ इंडियन"},
    **{"seafood": "सीफ़ूड", "street food": "स्ट्रीट फ़ूड"},
}
_MEALS = {"breakfast": "नाश्ते", "lunch": "लंच", "lunchtime": "लंच", "dinner": "डिनर"}
_WHOSE = {"limit": "आपकी लिमिट", "budget": "आपका बजट"}


def _and(text: str) -> str:
    """ "A, B and C" or "A or B". Only the last of them joins."""
    return re.sub(r"^(.*) (and|or) ", _last, text)


def _last(match: re.Match[str]) -> str:
    return f"{match[1]} {'और' if match[2] == 'and' else 'या'} "


def _kind(words: str | None) -> str:
    """ "spicy non-veg " """
    return "".join(f"{_KINDS[word]} " for word in (words or "").lower().split())


def _cuisine(name: str) -> str:
    return _CUISINES.get(name.lower().strip(), name.strip())


def _clock(text: str) -> str:
    """ "10:30 pm" is "रात 10:30 बजे"."""
    time, half = text.split()
    hour = int(time.split(":")[0]) % 12 + (12 if half.lower() == "pm" else 0)
    names = ((4, "रात"), (12, "सुबह"), (16, "दोपहर"), (20, "शाम"), (24, "रात"))
    return f"{next(name for until, name in names if hour < until)} {time} बजे"


def _dishes(text: str, of: str = "का") -> str:
    """ "2 x Naan from Tandoor Point 12 and 1 x Dosa from Dosa Hub 7", or "the Dosa from ..."."""
    parts = []
    for part in re.split(r" and (?=\d+ x )", text):
        whole = re.fullmatch(r"(the )?(.+) from (.+)", part)
        if not whole:
            parts.append(part.removeprefix("the "))
        else:
            parts.append(f"{whole[3]} {of if whole[1] else 'से'} {whole[2]}")
    return " और ".join(parts)


def _added(text: str) -> str:
    """ "the Dosa, the Idli and 2 x Lassi"."""

    def one(item: str) -> str:  # "2 x Dosa from Dosa Co 25"
        item = item.removeprefix("the ")
        whole = re.fullmatch(r"(\d+ x )?(.+) from (.+)", item)
        return f"{whole[3]} का {whole[1] or ''}{whole[2]}" if whole else item

    return " और ".join(
        ", ".join(map(one, re.split(r", (?=the |\d+ x )", part))) for part in _items_and(text)
    )


def _items_and(text: str) -> list[str]:
    return re.split(r" and (?=the |\d+ x )", text)


def _choices(text: str) -> str:
    """ "Dosa from Dosa Hub 7 or Idli"."""
    return " या ".join(
        f"{whole[2]} का {whole[1]}" if (whole := re.fullmatch(r"(.+) from (.+)", part)) else part
        for part in text.split(" or ")
    )


def _food(name: str) -> str:
    tastes = {"spicy food": "तीखा खाना", "mild food": "कम तीखा खाना"}
    if name.lower() in tastes:
        return tastes[name.lower()]
    whole = re.fullmatch(r"(.+) food", name, re.IGNORECASE)
    return f"{_cuisine(whole[1])} खाना" if whole else _cuisine(name)


def _foods(text: str) -> str:
    whole = re.fullmatch(r"(.+) and (.+)", text)
    parts = [*whole[1].split(", "), whole[2]] if whole else [text]
    names = [_food(part) for part in parts]
    return " और ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _facts(text: str) -> str:
    """ "you're vegetarian, you like paneer and you don't like mushroom"."""
    starts = r"you(?:'re| like| don't like| avoid) "
    said = []
    for part in re.split(rf"(?:, | and )(?={starts})", text, flags=re.IGNORECASE):
        whole = re.fullmatch(rf"({starts})(.+)", part, re.IGNORECASE)
        if not whole:
            raise ValueError(text)
        about, what = whole[1].lower().strip(), whole[2]
        if about == "you're":
            said.append(f"आप {_DIETS[what.lower()]} हैं")
        elif about == "you avoid":
            said.append(f"आप {_and(what)} नहीं खाते")
        else:
            said.append(f"आपको {_foods(what)} पसंद {'नहीं ' if 'don' in about else ''}है")
    return " और ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)


_LIMITS = (
    r"(?:(?:under Rs (?P<max>\d+)|for the Rs (?P<left>\d+) left of your Rs (?P<whole>\d+) limit)"
    r"(?: and )?)?(?:within (?P<minutes>\d+) minutes)?"
)


def _limits(match: re.Match[str]) -> str:
    said = []
    if match["max"]:
        said.append(f"Rs {match['max']} के अंदर")
    if match["left"]:
        said.append(f"आपकी Rs {match['whole']} की लिमिट के बचे Rs {match['left']} में")
    if match["minutes"]:
        said.append(f"{match['minutes']} मिनट के अंदर")
    return " और ".join(said)


# What app/core/catalog.py says was asked for: "spicy Chinese food under Rs 300 here"
_ASKED = (
    r"(?P<spice>spicy |mild )?(?P<diet>Jain |vegetarian )?(?P<nonveg>non-veg )?"
    r"(?P<what>(?:(?! (?:that|which|but|because|so|and|yet)\b).)+?)"
    r"(?: under Rs (?P<max>\d+)(?: for (?P<count>\d+))?)?(?: within (?P<minutes>\d+) minutes)?"
    r"(?: from a restaurant rated (?P<rated>[\d.]+) or more)?(?P<here> here)?"
)


def _asked(match: re.Match[str]) -> str:
    what, place = match["what"], ""
    if at := re.fullmatch(r"food at (.+)", what, re.IGNORECASE):
        what, place = "खाना", f"{at[1]} में "
    elif what.lower() == "food":
        what = "खाना"
    else:
        what = _food(what)
    words = [
        "यहाँ" if match["here"] else "",
        f"{match['rated']} या उससे ज़्यादा रेटिंग वाले रेस्टोरेंट से" if match["rated"] else "",
        f"{match['count']} के लिए" if match["count"] else "",
        f"Rs {match['max']} के अंदर" if match["max"] else "",
        f"{match['minutes']} मिनट के अंदर" if match["minutes"] else "",
        _SPICY[match["spice"].strip().lower()] if match["spice"] else "",
        _DIETS[match["diet"].strip().lower()] if match["diet"] else "",
        "नॉन-वेज" if match["nonveg"] else "",
        what,
    ]
    return place + " ".join(word for word in words if word)


def _reason(text: str) -> str:
    """Why they can't have it."""
    if m := re.fullmatch(r"it doesn't fit your (\S+) diet", text):
        return f"वह आपकी {_DIETS[m[1].lower()]} डाइट के हिसाब से नहीं है"
    if m := re.fullmatch(r"it isn't safe for you: it has (.+)", text):
        return f"वह आपके लिए सुरक्षित नहीं है: उसमें {m[1]} है"
    if m := re.fullmatch(r"it doesn't suit your (\S+) diet and your allergies \((.+)\)", text):
        return f"वह आपकी {_DIETS[m[1].lower()]} डाइट और एलर्जी ({m[2]}) के हिसाब से नहीं है"
    raise ValueError(text)


def _why_too_much(text: str) -> str:
    """ "over Rs 2000 and over your budget of Rs 500"."""
    text = re.sub(r"over your budget of (Rs \d+)", r"आपके बजट \1 से ज़्यादा", text)
    return re.sub(r"over (Rs \d+)", r"\1 से ज़्यादा", text).replace(" and ", " और ")


def _total(match: re.Match[str]) -> str:
    """The first line of a preview. `address` is what they typed themselves."""
    dishes = re.sub(r"From (.+?): (.+?)\. ", r"\1 से: \2। ", match["dishes"])
    return f"{dishes}कुल Rs {match['total']}, लगभग {match['minutes']} मिनट, पता: {match['address']}।"


def _order(match: re.Match[str]) -> str:
    places = _and(match["places"])
    return f"{places} से आपका ऑर्डर #{match['id']} {_STATUS[match['status']]}।"


# --- whole lines and sentences ---

Say = str | Callable[[re.Match[str]], str]


def _rules(*rules: tuple[str, Say]) -> list[tuple[re.Pattern[str], Say]]:
    return [(re.compile(pattern, re.IGNORECASE), say) for pattern, say in rules]


_NAME = r"(?:, (?P<name>[^,.!?]+))?"  # what we call them


def _named(words: str, end: str) -> Callable[[re.Match[str]], str]:
    return lambda m: f"{words}{', ' + m['name'] if m['name'] else ''}{end}"


_LINES = _rules(
    (
        r"(?P<dishes>(?:From .+?: .+?\. )+)Total Rs (?P<total>\d+), about (?P<minutes>\d+) "
        r"minutes, to (?P<address>.+)\.",
        _total,
    ),
    (
        r"(\d+)\. (.+?)(?: from (.+))?: Rs (\d+), about (\d+) minutes",
        lambda m: f"{m[1]}. {m[2]}{f', {m[3]} से' if m[3] else ''}: Rs {m[4]}, लगभग {m[5]} मिनट",
    ),
    (
        r"(\d+)\. (.+): (.+), rated ([\d.]+), about (\d+) minutes",
        lambda m: f"{m[1]}. {m[2]}: {_cuisine(m[3])}, रेटिंग {m[4]}, लगभग {m[5]} मिनट",
    ),
    (r"Closed now: (.+)\.", r"अभी बंद हैं: \1।"),
)

_SORTED = r"(?:, (?P<first>cheapest|fastest|best rated) first)?"
_KIND = r"(?P<kind>(?:spicy |mild |non-veg )*)"


def _list(words: Callable[[re.Match[str]], str] | str) -> Callable[[re.Match[str]], str]:
    """The heading of a list, with what it is sorted by."""

    def say(match: re.Match[str]) -> str:
        first = match["first"]
        text = words if isinstance(words, str) else words(match)
        return f"{text}{f', {_FIRST[first.lower()]} पहले' if first else ''}:"

    return say


_HEADINGS = _rules(
    (
        rf"(?P<place>.+?) (?P<also>also )?has(?: these {_KIND}dishes)?{_SORTED}:",
        _list(lambda m: f"{m['place']} में {'ये भी' if m['also'] else 'ये'} {_kind(m['kind'])}डिश हैं"),
    ),
    (
        rf"you can have(?: these {_KIND}dishes)?{_SORTED}:",
        _list(lambda m: f"आपके लिए ये {_kind(m['kind'])}डिश हैं"),
    ),
    (rf"here's the menu{_SORTED}:", _list("ये रहा मेन्यू")),
    (
        rf"here's what I found for {_KIND}(?P<names>.+?){_SORTED}:",
        _list(lambda m: f"{_kind(m['kind'])}{_and(m['names'])} के लिए ये मिला"),
    ),
    (
        rf"here's more {_KIND}(?P<names>.+?){_SORTED}:",
        _list(lambda m: f"{_kind(m['kind'])}{_and(m['names'])} के और विकल्प"),
    ),
    (
        rf"more {_KIND}dishes that suit you{_SORTED}:",
        _list(lambda m: f"आपके लिए कुछ और {_kind(m['kind'])}डिश"),
    ),
    (rf"the best rated dishes that suit you{_SORTED}:", _list("आपके लिए सबसे अच्छी रेटिंग वाली डिश")),
    (rf"dishes that suit you{_SORTED}:", _list("आपके लिए ये डिश हैं")),
    (rf"my pick for you{_SORTED}:", _list("आपके लिए मेरी पसंद")),
    (
        r"these come closest, but they're all over your limit:",
        "ये सबसे करीब हैं, पर सब आपकी लिमिट से ऊपर हैं:",
    ),
    (r"I have some sweets you might like:", "ये मिठाइयाँ आपको पसंद आ सकती हैं:"),
    (r"I have other options you might like:", "ये दूसरी चीज़ें आपको पसंद आ सकती हैं:"),
    (r"every restaurant here is closed right now:", "यहाँ के सभी रेस्टोरेंट अभी बंद हैं:"),
    (
        r"(\d+) (.+ )?restaurants deliver to you now, best rated first:",
        lambda m: (
            f"अभी {m[1]} {_cuisine(m[2]) + ' ' if m[2] else ''}रेस्टोरेंट आप तक पहुँचा रहे हैं, "
            "सबसे अच्छी रेटिंग वाला पहले:"
        ),
    ),
    (
        r"one (.+ )?restaurant delivers to you now:",
        lambda m: f"अभी एक {_cuisine(m[1]) + ' ' if m[1] else ''}रेस्टोरेंट आप तक पहुँचा रहा है:",
    ),
)

_CLOCK = r"(\d+(?::\d+)? [ap]m)"
_SENTENCES = _rules(
    # Money, and what a yes means. Each of these says exactly what the English does.
    (
        r"With (.+?)(?: instead of the (.+))?, your order would be Rs (\d+), over your "
        r"(limit|budget) of Rs (\d+)\. (?:(Add it|Add them|Swap)|Make it (\d+)) anyway\?",
        lambda m: (
            f"{f'{_and(m[2])} की जगह ' if m[2] else ''}{_dishes(m[1], 'के')} के साथ आपका ऑर्डर "
            f"Rs {m[3]} का हो जाएगा, "
            f"जो {_WHOSE[m[4].lower()].replace('आपका', 'आपके')} Rs {m[5]} से ज़्यादा है। "
            + (
                f"फिर भी {m[7]} कर दूँ?"
                if m[7]
                else "फिर भी बदल दूँ?"
                if m[6].lower() == "swap"
                else "फिर भी डाल दूँ?"
            )
        ),
    ),
    (
        r"The total is Rs (\d+), over your limit of Rs (\d+)\.",
        r"कुल Rs \1 है, जो आपकी लिमिट Rs \2 से ज़्यादा है।",
    ),
    (r"Go on anyway\?", "फिर भी आगे बढ़ें?"),
    (r"Or tell me what to take out\.", "या बताइए कि क्या हटाना है।"),
    (r"Remove items or choose cheaper ones\.", "कुछ हटाइए या सस्ती चीज़ें चुनिए।"),
    (r"This would make Rs (\d+)\.", r"इससे कुल Rs \1 हो जाएगा।"),
    (r"Your limit is Rs (\d+)\.", r"आपकी लिमिट Rs \1 है।"),
    (r"Over your limit of Rs (\d+) for this order\.", r"इस ऑर्डर की आपकी लिमिट Rs \1 से ज़्यादा।"),
    (r"Shall I place the order for Rs (\d+) now\?", r"क्या Rs \1 का ऑर्डर अभी दे दूँ?"),
    (r"Reply yes to place the order\.", "ऑर्डर देने के लिए हाँ कहिए।"),
    (
        r"Please check: Rs (\d+) is (.+)\.",
        lambda m: f"ज़रा देख लीजिए: Rs {m[1]}, जो {_why_too_much(m[2])} है।",
    ),
    (
        r"Reply yes again to place the order for Rs (\d+)\.",
        r"Rs \1 का ऑर्डर देने के लिए एक बार फिर हाँ कहिए।",
    ),
    (
        rf"Order #(\d+) is placed{_NAME.replace('.!?', '!?:')}: Rs (\d+), about (\d+) minutes\.",
        lambda m: (
            f"{m['name'] + ', ' if m['name'] else ''}आपका ऑर्डर #{m[1]} हो गया है: Rs {m[3]}, "
            f"लगभग {m[4]} मिनट।"
        ),
    ),
    (
        r"Ask me to track it, or to cancel it before they start cooking\.",
        "इसे ट्रैक करने के लिए कहिए, या खाना बनने से पहले रद्द करने के लिए।",
    ),
    (r"That's longer than the (\d+) minutes you asked for\.", r"यह आपके बताए \1 मिनट से ज़्यादा है।"),
    (
        r"Your cart or the preview changed, so here it is again\.",
        "आपका कार्ट बदल गया था, इसलिए इसे फिर से देखिए।",
    ),
    (
        r"Your (limit|budget) no longer counts for this order\.",
        lambda m: f"इस ऑर्डर के लिए {_WHOSE[m[1].lower()]} अब लागू नहीं है।",
    ),
    (
        r"Your order is Rs (\d+) already, and your limit is Rs (\d+)\.",
        r"आपका ऑर्डर पहले से Rs \1 का है, और आपकी लिमिट Rs \2 है।",
    ),
    (r"That's what is left of your Rs (\d+) limit\.", r"आपकी Rs \1 की लिमिट में इतना ही बचा है।"),
    # Allergies and diets
    (
        r"Allergen information is the restaurant's own labelling\.",
        "एलर्जी की जानकारी रेस्टोरेंट के अपने लेबल से है।",
    ),
    (
        r"Dishes aren't labelled for '(.+)', so we can't confirm any dish is free of it\.",
        r"डिश पर '\1' का लेबल नहीं होता, इसलिए हम पक्का नहीं कह सकते कि कोई डिश इससे मुक्त है।",
    ),
    (r"Only dishes with it in their name are hidden\.", "सिर्फ़ वे डिश छिपाई गई हैं जिनके नाम में यह है।"),
    (r"(.+) contains (.+)\.", r"\1 में \2 है।"),
    (
        r"(.+) is not allowed on a (\S+) diet\.",
        lambda m: f"{m[1]} {_DIETS[m[2].lower()]} डाइट में नहीं आता।",
    ),
    (r"Choose another(?: dish)?\.", "कोई दूसरा चुनिए।"),
    (r"I removed (.+?): it has (.+)\.", r"मैंने \1 हटा दिया: उसमें \2 है।"),
    (
        r"I removed (.+?): it isn't (\S+)\.",
        lambda m: f"मैंने {m[1]} हटा दिया: वह {_DIETS[m[2].lower()]} नहीं है।",
    ),
    (
        r"(?:You asked for (\S+) food|You told me you're (\S+)), so I've left out the (.+)\.",
        lambda m: f"आपने {_DIETS[(m[1] or m[2]).lower()]} खाना कहा था, इसलिए मैंने {m[3]} छोड़ दिया है।",
    ),
    (r"Would you like it after all\?", "क्या आपको फिर भी वह चाहिए?"),
    (
        r"From now on I'll leave out every dish with (.+)\.",
        lambda m: f"अब से {_and(m[1])} वाली कोई भी डिश नहीं दिखाई जाएगी।",
    ),
    (
        r"In this chat I'll leave out every dish with (.+)\.",
        lambda m: f"इस चैट में {_and(m[1])} वाली कोई भी डिश नहीं दिखाई जाएगी।",
    ),
    (
        r"In this chat I'll show you only vegetarian dishes\.",
        "इस चैट में सिर्फ़ शाकाहारी डिश दिखाई जाएगी।",
    ),
    (
        r"Okay, dishes with (.+) can show up in this chat again\.",
        lambda m: f"ठीक है, इस चैट में {_and(m[1])} वाली डिश फिर से दिखाई जाएगी।",
    ),
    (
        r"Okay, it doesn't have to be (?!vegan)(\S+)\.",
        lambda m: f"ठीक है, {_DIETS[m[1].lower()]} होना ज़रूरी नहीं है।",
    ),
    (
        r"Your profile says no (.+), so I still leave that out\.",
        lambda m: f"आपकी प्रोफ़ाइल में {_and(m[1])} नहीं लिखा है, इसलिए वह अभी भी नहीं दिखाई जाएगी।",
    ),
    (r"Okay, it doesn't have to be vegan\.", "ठीक है, वीगन होना ज़रूरी नहीं है।"),
    (
        r"The cheapest of those is (?:the )?(.+) from (.+), for Rs (\d+)\.",
        lambda m: f"इनमें सबसे सस्ता {m[2]} का {m[1]} है, Rs {m[3]} में।",
    ),
    (
        r"The fastest of those is (?:the )?(.+) from (.+), in about (\d+) minutes\.",
        lambda m: f"इनमें सबसे जल्दी {m[2]} का {m[1]} आएगा, लगभग {m[3]} मिनट में।",
    ),
    (r"I've added that to your profile\.", "यह आपकी प्रोफ़ाइल में जोड़ दिया है।"),
    (
        r"Your profile says (\S+), so I keep to that\.",
        lambda m: f"आपकी प्रोफ़ाइल में {_DIETS[m[1].lower().strip(',')]} लिखा है, इसलिए वही चलेगा।",
    ),
    (
        r"If you eat eggs, choose Eggetarian in your profile\.",
        "अगर आप अंडा खाते हैं, तो अपनी प्रोफ़ाइल में Eggetarian चुनिए।",
    ),
    (r"You can change it there\.", "आप इसे वहाँ बदल सकते हैं।"),
    (
        r"Its other (\d+) dishes (are vegetarian, or )?don't fit your diet, allergies or limits\.",
        lambda m: (
            f"इसकी बाकी {m[1]} डिश {'शाकाहारी हैं, या ' if m[2] else ''}आपकी डाइट, एलर्जी या लिमिट के "
            "हिसाब से नहीं हैं।"
        ),
    ),
    # The cart
    (r"I've added (.+)\.", lambda m: f"{_added(m[1])} कार्ट में डाल दिया है।"),
    (r"I've removed (.+)\.", lambda m: f"{_added(m[1])} कार्ट से हटा दिया है।"),
    (r"It's (\d+ x .+) now\.", lambda m: f"अब {_added(m[1])} है।"),
    (
        r"There's no (.+) in your cart, only (.+)\.",
        lambda m: f"आपके कार्ट में {m[1]} नहीं है, सिर्फ़ {_added(m[2])} है।",
    ),
    (r"What would you like to change\?", "क्या बदलना है?"),
    (r"Shall I take everything out of your cart\?", "क्या कार्ट से सब कुछ हटा दूँ?"),
    (
        r"Shall I cancel order #(\d+), Rs (\d+)\?",
        r"क्या ऑर्डर #\1, Rs \2, रद्द कर दूँ?",
    ),
    (r"The label of the (.+) lists no allergens\.", r"\1 के लेबल पर कोई एलर्जी वाली चीज़ नहीं लिखी है।"),
    (
        r"The label of the (.+?) lists (.+?)(?:, but not (.+))?\.",
        lambda m: f"{m[1]} के लेबल पर {_and(m[2])} लिखा है{f', पर {_and(m[3])} नहीं' if m[3] else ''}।",
    ),
    (
        r'There is more on the menu: say "show more", or name a dish, a restaurant or a '
        r"cuisine: (.+)\.",
        lambda m: (
            'मेन्यू में और भी है: "और दिखाओ" कहिए, या कोई डिश, रेस्टोरेंट या खाने का प्रकार बताइए: '
            f"{', '.join(map(_cuisine, m[1].split(', ')))}।"
        ),
    ),
    (r"Updated\.", "बदल दिया है।"),
    (r"Done\.", "हो गया।"),
    (r"That's already in your cart\.", "यह पहले से आपके कार्ट में है।"),
    (r"I took the first one, from (.+)\.", r"मैंने पहला वाला लिया, \1 से।"),
    (r"Your cart is empty(?: now)?\.", "आपका कार्ट खाली है।"),
    (
        r"Your cart is empty, so there's nothing to change yet\.",
        "आपका कार्ट खाली है, इसलिए बदलने को कुछ नहीं है।",
    ),
    (r"Add a dish first\.", "पहले कोई डिश डालिए।"),
    (
        r"Your cart: (.+), Rs (\d+), about (\d+) minutes\.",
        lambda m: f"आपका कार्ट: {_dishes(m[1])}, Rs {m[2]}, लगभग {m[3]} मिनट।",
    ),
    (
        r"You (?:still )?have (.+) in your cart\.",
        lambda m: (
            f"आपके कार्ट में {re.sub(r'^(\d+) dishes$', r'\1 डिश', _and(m[1]))} "
            f"{'हैं' if ' and ' in m[1] or m[1].endswith(' dishes') else 'है'}।"
        ),
    ),
    (r"Would you like to add something else\?", "क्या कुछ और जोड़ना है?"),
    (
        r"What would you like(?: instead)?\?",
        lambda m: "इसकी जगह क्या चाहिए?" if "instead" in m[0] else "आपको क्या चाहिए?",
    ),
    (r"Okay\.", "ठीक है।"),
    (r"Okay, I've left that out\.", "ठीक है, वह छोड़ दिया।"),
    (
        r"Say \"checkout\" to order what is in your cart, or tell me what you'd like instead\.",
        'कार्ट का ऑर्डर देने के लिए "चेकआउट" कहिए, या बताइए कि इसकी जगह क्या चाहिए।',
    ),
    (r"Okay, I haven't placed anything\.", "ठीक है, कोई ऑर्डर नहीं दिया है।"),
    (
        r"Your cart is as it was: say checkout when you're ready, or tell me what to change\.",
        'आपका कार्ट वैसा ही है: तैयार हों तो "चेकआउट" कहिए, या बताइए कि क्या बदलना है।',
    ),
    (r"Tell me when you'd like something to eat\.", "जब कुछ खाना हो तो बताइए।"),
    # Choosing
    (r"Which one would you like\?", "आपको कौन सा चाहिए?"),
    (r"Would you like it\?", "क्या यह चाहिए?"),
    (r"Would you like it again\?", "क्या यह फिर से चाहिए?"),
    (r"Which one\?", "कौन सा?"),
    (r"Say its number or its name\.", "उसका नंबर या नाम बताइए।"),
    (
        r"Say its number, or tell me a dish, a mood or a budget\.",
        "उसका नंबर कहिए, या कोई डिश, मूड या बजट बताइए।",
    ),
    (r"Which one(?: do you mean)?: (.+)\?", lambda m: f"कौन सा: {_choices(m[1])}?"),
    (r"Still choosing\?", "अभी सोच रहे हैं?"),
    (
        r"Take one of the dishes above, or tell me a dish, a mood or a budget\.",
        "ऊपर की कोई डिश चुनिए, या कोई डिश, मूड या बजट बताइए।",
    ),
    (r"You can still have one of those above\.", "ऊपर वाली कोई डिश आप अब भी ले सकते हैं।"),
    (r"Those are the dishes above\.", "ये वही ऊपर वाली डिश हैं।"),
    (r"Those above are all the dishes that suit you\.", "ऊपर वाली ही सारी डिश आपके लिए हैं।"),
    (r"Nothing is faster than those above\.", "ऊपर वालों से जल्दी कुछ नहीं आएगा।"),
    (
        r"The first is (.+), in about (\d+) minutes\.",
        lambda m: f"सबसे पहले {_dishes(m[1])}, लगभग {m[2]} मिनट में।",
    ),
    (r"Nothing is cheaper than those above\.", "ऊपर वालों से सस्ता कुछ नहीं है।"),
    (
        r"The lowest price is Rs (\d+), for (.+)\.",
        lambda m: f"सबसे कम दाम Rs {m[1]} है, {_dishes(m[2], 'के')} के लिए।",
    ),
    (r"The list above has all of them\.", "ऊपर की सूची में सभी हैं।"),
    (r"There is no minimum order\.", "कम से कम ऑर्डर की कोई शर्त नहीं है।"),
    (r"None of them is taking orders right now\.", "अभी इनमें से कोई ऑर्डर नहीं ले रहा।"),
    (
        r'You can also name a dish or cuisine, or say "menu" to see more\.',
        'आप कोई डिश या खाने का प्रकार भी बता सकते हैं, या और देखने के लिए "मेन्यू" कहिए।',
    ),
    (
        r'Say "show more" for others, or name a dish or a cuisine\.',
        'और डिश के लिए "और दिखाओ" कहिए, या कोई डिश या खाने का प्रकार बताइए।',
    ),
    (
        r'There is more: say "show more", or name a dish, a cuisine or a restaurant\.',
        'और भी है: "और दिखाओ" कहिए, या कोई डिश, खाने का प्रकार या रेस्टोरेंट बताइए।',
    ),
    (r'To see more, say "no limit"\.', 'और देखने के लिए "कोई लिमिट नहीं" कहिए।'),
    (
        r'Say "no limit" to see more, or name a dish\.',
        'और देखने के लिए "कोई लिमिट नहीं" कहिए, या कोई डिश बताइए।',
    ),
    (r"That's all there is of that\.", "इसमें बस इतना ही है।"),
    (r"That's everything (.+) has for you\.", r"\1 में आपके लिए बस इतना ही है।"),
    (rf"That's everything {_LIMITS}\.", lambda m: f"{_limits(m)} बस इतना ही है।"),
    (
        r"You've seen everything that suits you now, so here is the best again\.",
        "आप अपने लिए सब कुछ देख चुके हैं, इसलिए सबसे अच्छी डिश फिर से।",
    ),
    (r"Sorry, I didn't understand that\.", "माफ़ कीजिए, यह समझ नहीं आया।"),
    (r"Which dish or cuisine would you like\?", "आपको कौन सी डिश या किस तरह का खाना चाहिए?"),
    (
        r'You can also say "menu" to see what suits you\.',
        'अपने लिए डिश देखने के लिए "मेन्यू" भी कह सकते हैं।',
    ),
    (r"Sorry, I couldn't work that out\.", "माफ़ कीजिए, यह नहीं हो पाया।"),
    (r"Could you put it another way\?", "क्या आप इसे दूसरे शब्दों में कह सकते हैं?"),
    # Nothing found, and why
    (r"I couldn't find (.+)\.", r"मुझे \1 नहीं मिला।"),
    (r"Did you mean (.+)\?", r"क्या आपका मतलब \1 है?"),
    (r"I can't find a restaurant called (.+) near you\.", r"मुझे आपके पास \1 नाम का रेस्टोरेंट नहीं मिला।"),
    (
        r"I can't find an earlier order of yours(?: from (.+))?\.",
        lambda m: f"मुझे {m[1] + ' से ' if m[1] else ''}आपका कोई पुराना ऑर्डर नहीं मिला।",
    ),
    (r"This is for (.+), not (.+)\.", r"यह \2 के लिए नहीं, \1 के लिए है।"),
    (r"No restaurant in (.+) is open right now\.", r"\1 में अभी कोई रेस्टोरेंट खुला नहीं है।"),
    (rf"The first one opens at {_CLOCK}\.", lambda m: f"पहला {_clock(m[1])} खुलेगा।"),
    (rf"(.+) is closed until {_CLOCK}\.", lambda m: f"{m[1]} {_clock(m[2])} तक बंद है।"),
    (r"(.+) is closed right now\.", r"\1 अभी बंद है।"),
    (
        rf"(.+) has it, and opens at {_CLOCK}\.",
        lambda m: f"{m[1]} में यह है, और वह {_clock(m[2])} खुलेगा।",
    ),
    (
        rf"(.+) is one, and opens at {_CLOCK}\.",
        lambda m: f"{m[1]} ऐसा है, और वह {_clock(m[2])} खुलेगा।",
    ),
    (r"(.+) is in (.+); you can order only in (.+)\.", r"\1 \2 में है; आप सिर्फ़ \3 में ऑर्डर कर सकते हैं।"),
    (
        r"(sorry, )?there's no (.+?) restaurant (open )?in (.+?), only (.+)\.",
        lambda m: (
            f"{'माफ़ कीजिए, ' if m[1] else ''}{m[4]} में कोई {_cuisine(m[2])} रेस्टोरेंट "
            f"{'खुला ' if m[3] else ''}नहीं है, सिर्फ़ {', '.join(map(_cuisine, m[5].split(', ')))}।"
        ),
    ),
    (
        r"(sorry, )?there's no (.+) at any (open )?restaurant in (.+)\.",
        lambda m: (
            f"{'माफ़ कीजिए, ' if m[1] else ''}{m[4]} के किसी {'खुले ' if m[3] else ''}रेस्टोरेंट में "
            f"{_food(m[2])} नहीं है।"
        ),
    ),
    (
        rf"(?P<sorry>sorry, )?there's no {_KIND}(?P<what>.+) at (?P<place>.+) that suits you\.",
        lambda m: (
            f"{'माफ़ कीजिए, ' if m['sorry'] else ''}{m['place']} में आपके लिए {_kind(m['kind'])}"
            f"{m['what'].replace(' or ', ' या ')} नहीं है।"
        ),
    ),
    (
        r"There is other (.+) here, but (it .+)\.",
        lambda m: f"यहाँ दूसरा {m[1]} है, पर {_reason(m[2])}।",
    ),
    (
        rf"There is {_ASKED}, but (?P<why>it .+)\.",
        lambda m: f"{_asked(m)} है, पर {_reason(m['why'])}।",
    ),
    (
        rf"(?P<sorry>sorry, )?there's no {_ASKED}\.",
        lambda m: f"{'माफ़ कीजिए, ' if m['sorry'] else ''}{_asked(m)} नहीं है।",
    ),
    # Earlier orders
    (
        r"Your usual from (.+?) \((\d+ x .+), Rs (\d+)\), or something else\?",
        lambda m: f"{_and(m[1])} से आपका हमेशा वाला ({m[2]}, Rs {m[3]}), या कुछ और?",
    ),
    (
        r"Would you like (.+) again, or something else\?",
        lambda m: f"क्या {_dishes(m[1])} फिर से चाहिए, या कुछ और?",
    ),
    (r"That's (\d+ x .+)\.", lambda m: f"वह है {_dishes(m[1])}।"),
    (r"Order #(?P<id>\d+) from (?P<places>.+) is (?P<status>\w+)\.", _order),
    (
        r"Demo: the status is simulated and sped up, reaching DELIVERED "
        r"(\d+) seconds after ordering\.",
        r"डेमो: स्थिति नकली और तेज़ है, ऑर्डर के \1 सेकंड बाद पहुँच जाता है।",
    ),
    (r"The delivery estimate is (\d+) minutes\.", r"डिलीवरी का अनुमान \1 मिनट है।"),
    (r"The order is ([A-Z_]+)\.", lambda m: f"ऑर्डर {_STATUS[m[1]]}।"),
    (
        r"Only PLACED or ACCEPTED orders can be cancelled\.",
        "ऑर्डर सिर्फ़ खाना बनना शुरू होने से पहले रद्द हो सकता है।",
    ),
    (r"You haven't placed an order yet\.", "आपने अभी तक कोई ऑर्डर नहीं दिया है।"),
    (r"You haven't ordered that before\.", "आपने यह पहले कभी ऑर्डर नहीं किया।"),
    (r"No such order\.", "ऐसा कोई ऑर्डर नहीं है।"),
    # What we know about them
    (rf"Here's what I know about you{_NAME}:", _named("आपके बारे में मुझे यह पता है", ":")),
    (r"You have no special diet\.", "आप सब कुछ खाते हैं।"),
    (r"Your budget is Rs (\d+)\.", r"आपका बजट Rs \1 है।"),
    (r"Your usual is (.+)\.", lambda m: f"आपका हमेशा वाला ऑर्डर: {_dishes(m[1])}।"),
    (
        r"You often order (.+?), so that comes first\.",
        lambda m: f"आप अक्सर {_and(m[1])} मँगवाते हैं, इसलिए वह पहले।",
    ),
    (r"You often order (.+)\.", lambda m: f"आप अक्सर {_and(m[1])} मँगवाते हैं।"),
    (r"I'll remember that you eat everything\.", "याद रहेगा कि आप सब कुछ खाते हैं।"),
    (r"I'll remember that (you.+)\.", lambda m: f"याद रहेगा कि {_facts(m[1])}।"),
    (r"Yes, I remember: (you.+)\.", lambda m: f"हाँ, याद है: {_facts(m[1])}।"),
    (
        r"Okay, I've forgotten that (you.+)\.",
        lambda m: f"ठीक है, अब यह याद नहीं रखा जाएगा कि {_facts(m[1])}।",
    ),
    (r"I hadn't remembered anything about that\.", "मुझे इसके बारे में कुछ याद नहीं था।"),
    (
        r"Your profile is as it was: your diet, allergies and budget\.",
        "आपकी प्रोफ़ाइल वैसी ही है: आपकी डाइट, एलर्जी और बजट।",
    ),
    (
        r'If that changes, tell me, or say "forget everything"\.',
        'अगर यह बदले तो बताइए, या "सब कुछ भूल जाओ" कहिए।',
    ),
    (
        r"Tell me what you like, such as \"I love paneer\", and I'll remember it\.",
        'अपनी पसंद बताइए, जैसे "मुझे पनीर पसंद है", और वह याद रहेगी।',
    ),
    (
        r"(you(?:'re| like| don't like| avoid) .+), so that comes first\.",
        lambda m: f"{_facts(m[1])}, इसलिए वह पहले।",
    ),
    (r"(you(?:'re| like| don't like| avoid) .+)\.", lambda m: f"{_facts(m[1])}।"),
    # The time of day and the weather (app/core/moment.py)
    (
        r"It's (breakfast time|lunchtime|dinner time), so \w+ dishes come first\.",
        lambda m: f"{_MEALS[m[1].lower().split(' ')[0]]} का समय है, इसलिए उसकी डिश पहले।",
    ),
    (r"It's snack time, so snacks come first\.", "स्नैक्स का समय है, इसलिए स्नैक्स पहले।"),
    (r"It's late, so light dishes come first\.", "रात हो गई है, इसलिए हल्की डिश पहले।"),
    (
        r"It's raining in (.+), so chaat and hot snacks come first\.",
        r"\1 में बारिश हो रही है, इसलिए चाट और गरम स्नैक्स पहले।",
    ),
    (
        r"It's hot in (.+), so light and cool dishes come first\.",
        r"\1 में गर्मी है, इसलिए हल्की और ठंडी डिश पहले।",
    ),
    (
        r"It's cold in (.+), so warming dishes come first\.",
        r"\1 में ठंड है, इसलिए गरमाहट वाली डिश पहले।",
    ),
    (
        r"These are good for (breakfast|lunch|dinner)\.",
        lambda m: f"ये {_MEALS[m[1].lower()]} के लिए अच्छी हैं।",
    ),
    (r"These are good for a snack\.", "ये स्नैक्स के लिए अच्छी हैं।"),
    (r"These are light, for late at night\.", "ये हल्की हैं, देर रात के लिए।"),
    (r"Chaat and hot snacks go well with rain\.", "बारिश में चाट और गरम स्नैक्स अच्छे लगते हैं।"),
    (
        r"Light and cool dishes go well with a hot day\.",
        "गर्मी में हल्की और ठंडी डिश अच्छी लगती हैं।",
    ),
    (r"Warming dishes go well with a cold day\.", "ठंड में गरमाहट वाली डिश अच्छी लगती हैं।"),
    (r"I can't tell the weather right now\.", "अभी मौसम का पता नहीं है।"),
    (
        r"It's neither rainy, hot nor cold in (.+) right now\.",
        r"\1 में अभी न बारिश है, न गर्मी, न ठंड।",
    ),
    # Hello. A model writes most greetings, in the language of the message.
    (rf"Hi{_NAME}!", _named("नमस्ते", "!")),
    (rf"Hey again{_NAME}!", _named("फिर से नमस्ते", "!")),
    (rf"Happy to help{_NAME}\.", _named("आपकी मदद करके खुशी होगी", "।")),
    (
        r"Would you like (the .+ from .+|\d+ x .+ from .+)\?",
        lambda m: f"क्या {_dishes(m[1])} चाहिए?",
    ),
    # When a turn fails
    (r"Genie is very busy right now\.", "जिनी अभी बहुत व्यस्त है।"),
    (r"Please try again in a minute\.", "एक मिनट बाद फिर कोशिश कीजिए।"),
    (r"Genie couldn't finish that\.", "यह पूरा नहीं हो पाया।"),
    (r"Please try again\.", "फिर से कोशिश कीजिए।"),
)

_END = re.compile(r"(?<=[.!?…।\u2600-\u27bf\ufe0f\U0001f300-\U0001faff])\s+")  # or an emoji
_WITH_LIMITS = re.compile(rf"(?=under|for the Rs|within){_LIMITS}, (?P<rest>.+)", re.IGNORECASE)


def _numbers(text: str) -> list[str]:
    return sorted(re.findall(r"\d+", text))


def _by_rule(text: str, rules: list[tuple[re.Pattern[str], Say]]) -> str | None:
    """The first rule that fits, unless a number got lost: then it isn't what we think it is. Nor
    is it if a blank took in the end of a sentence."""
    for pattern, say in rules:
        if match := pattern.fullmatch(text):
            if rules is not _LINES and any(_END.search(blank or "") for blank in match.groups()):
                continue
            try:
                said = match.expand(say) if isinstance(say, str) else say(match)
            except (KeyError, ValueError):  # a word that we don't know there
                continue
            if _numbers(said) == _numbers(text):
                return said
    return None


def _sentence(text: str) -> str | None:
    if said := _by_rule(text, _HEADINGS if text.endswith(":") else _SENTENCES):
        return said
    if text.endswith(":"):
        if limited := _WITH_LIMITS.fullmatch(text):
            rest = _by_rule(limited["rest"], _HEADINGS)
            return rest and f"{_limits(limited)}, {rest}"
        return _by_rule(text, _SENTENCES)
    return None


def _line(line: str, language: str = "Hindi") -> list[tuple[str, bool]]:
    """The sentences of a line, and whether each is ready."""
    if language == "Hinglish":
        return [
            (in_latin(said), True) if ready else (said, language_of(said) != "English")
            for said, ready in _line(line)
        ]
    if is_hindi(line) and not re.search(r"[a-z]{3}", line) or not line.strip():
        return [(line, True)]
    if whole := _by_rule(line, _LINES):
        return [(whole, True)]
    parts, said = _END.split(line), []
    while parts:
        for count in range(min(3, len(parts)), 0, -1):  # a few rules are for two sentences
            text = " ".join(parts[:count])
            if hindi := _sentence(text):
                said.append((hindi, True))
                parts = parts[count:]
                break
        else:
            first = parts.pop(0)
            said.append((first, is_hindi(first) or not re.search(r"[A-Za-z]{2}", first)))
    return said


class Translator:
    """For one turn. Give it every event, and it gives back what to send on."""

    def __init__(self, model: Model, language: str = "Hindi"):
        self._model = model
        self.language = language
        self._known: dict[str, str] = {}  # English sentence: Hindi, from the model
        self._held: list[dict] = []  # from the first event that needs the model
        self.used: Usage | None = None

    async def turn(self, event: dict) -> list[dict]:
        last = event["type"] in ("done", "error")
        if self._held or self._left(event):
            self._held.append(event)
            if not last:
                return []
            left = [text for each in self._held for text in self._left(each)]
            await self._ask(list(dict.fromkeys(left)))
            events, self._held = self._held, []
        else:
            events = [event]
        return [self._in_hindi(each) for each in events]

    @staticmethod
    def _fields(event: dict) -> tuple[str, ...]:
        kinds = {
            **{"token": ("text",), "dishes": ("heading", "ending"), "restaurants": ("heading",)},
            "error": ("message",),
        }
        return kinds.get(event["type"], ())

    def _left(self, event: dict) -> list[str]:
        """The sentences that only a model can turn."""
        return [
            text
            for field in self._fields(event)
            for line in event[field].split("\n")
            for text, ready in _line(line, self.language)
            if not ready
        ]

    def _in_hindi(self, event: dict) -> dict:
        fields = self._fields(event)
        # The web app says its own words in this language too.
        return (
            event
            | {field: self._text(event[field]) for field in fields}
            | ({"language": self.language} if fields else {})
        )

    def _text(self, english: str) -> str:
        return "\n".join(
            " ".join(
                text if ready else self._known.get(text, text)
                for text, ready in _line(line, self.language)
            )
            for line in english.split("\n")
        )

    async def _ask(self, sentences: list[str]) -> None:
        """One question for all of them. What doesn't come back whole stays as it is."""
        hidden = [_hide(text) for text in sentences if not _MUST_BE_EXACT.search(text)]
        if not hidden:
            return
        lines = "\n".join(f"{n}| {text}" for n, (_, text, _) in enumerate(hidden, 1))
        messages = [SystemMessage(prompts.HINDI[self.language]), HumanMessage(lines)]
        try:
            async with asyncio.timeout(TRANSLATE_SECONDS):
                answer, self.used = await self._model.act(messages, [REPLY])
        except Exception as error:  # English is better than no answer
            logger.warning("No Hindi from the model (%s)", type(error).__name__)
            return
        words = answer.tool_calls[0]["args"].get("text") if answer.tool_calls else answer.text
        for number, said in re.findall(r"^\s*(\d+)\| *(.+?)\s*$", str(words or ""), re.MULTILINE):
            if 0 < int(number) <= len(hidden):
                english, _, kept = hidden[int(number) - 1]
                if whole := _put_back(said, kept, self.language):
                    self._known[english] = whole


# Allergies, and what a yes is for. A model never gets to put these into its own words.
_MUST_BE_EXACT = re.compile(
    r"\b(?:allerg\w+|contains?|safe|free of|label\w*|dairy|gluten|soy|peanuts?|tree.nuts?|nuts?"
    r"|eggs?|shellfish|yes|anyway|confirm\w*|total|plac(?:e|ed|ing)|cancel\w*)\b",
    re.IGNORECASE,
)
# Prices, numbers, quotes and names. A name has a capital, and isn't just the first word.
_KEEP = re.compile(
    r'"[^"]*"|Rs \d+|#?\d+(?:[.:]\d+)?'
    r"|\b[A-Z][\w'’&-]*(?: (?:[A-Z&][\w'’&-]*|\d+|\([A-Z][\w ]*\)))+"
    r"|(?<=[a-z,;:] )(?!I\b)[A-Z][\w-]+"
)


def _hide(text: str) -> tuple[str, str, list[str]]:
    kept: list[str] = []

    def hide(match: re.Match[str]) -> str:
        kept.append(match[0])
        return f"<{chr(96 + len(kept))}>"

    return text, _KEEP.sub(hide, text) if len(_KEEP.findall(text)) <= 26 else text, kept


def _put_back(said: str, kept: list[str], language: str) -> str | None:
    """None if anything we hid is missing or there twice, or if a number was made up."""
    marks = [f"<{chr(97 + number)}>" for number in range(len(kept))]
    if sorted(re.findall(r"<[a-z]>", said)) != marks:
        return None
    if not is_ours(re.sub(r"<[a-z]>", " ", said), language):
        return None
    if re.search(r"[\d०-९₹]", said):
        return None
    for mark, words in zip(marks, kept, strict=True):
        said = said.replace(mark, words)
    return said
