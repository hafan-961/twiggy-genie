"""What code can tell from a message's words, without asking a model."""

import difflib
import re

from app.core import rules

# Only a yes places an order: one of these, or one of _SURE and nothing but _WITH_A_YES. "Yes, but
# make it two" is an edit.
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
    *("go for it", "lets go", "let s go", "lets do it", "let s do it", "ji", "ha", "haan ha"),
    *("जी", "हा", "हाँ कर दीजिए"),
    "order it",
    "yes order it",
    *("order", "order now", "place my order", "proceed with the order", "proceed with my order"),
    *("continue with the order", "continue with my order"),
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
    *(
        " ".join(word for word in (yes, order, do) if word)
        for yes in ("हाँ", "हां", "हाँ जी", "हां जी", "जी हाँ", "जी हां", "बिल्कुल", "ठीक है", "यस")
        for order in ("ऑर्डर", "आर्डर", "कन्फर्म")
        for do in ("कर दो", "करो", "कर दीजिए", "करें", "दे दो", "")
        if do or order == "कन्फर्म"
    ),
    *("ऑर्डर करो", "ऑर्डर दे दो", "ऑर्डर कर दीजिए", "आर्डर कर दो", "कन्फर्म", "कन्फर्म करो"),
    *("कन्फर्म कर दो", "बिल्कुल", "यस", "जी बिल्कुल", "हाँ बिल्कुल", "हां बिल्कुल"),
}
_SURE = {
    *("yes", "yess", "y", "yeah", "yea", "yep", "yup", "sure", "confirm", "confirmed"),
    *("ya", "yaa", "yah", "yas", "yessir", "absolutely", "certainly", "definitely", "course"),
    *("haan", "haa", "han", "haanji", "hanji", "bilkul", "kardo"),  # see _KAR_DO
    *("हाँ", "हां", "यस", "बिल्कुल", "कन्फर्म", "करदो"),
}
_POLITE = {"genie", "ji", "just", "now", "ok", "okay", "please", "pls", "plz", "then"}
_WITH_A_YES = {
    *_POLITE,
    *("ahead", "do", "go", "it", "kar", "karo", "my", "of", "course", "order", "place", "thank"),
    *("thanks", "that", "the", "thing", "this", "you"),
    # "Yes, go ahead and place the order", "yes that's right", "haan bhai order kar do"
    *("all", "am", "and", "checkout", "continue", "correct", "done", "everything", "fine", "for"),
    *("good", "great", "i", "is", "let", "lets", "looks", "m", "perfect", "proceed", "right", "s"),
    *("to", "want", "with", "bhai", "bhaiya", "boss", "bro", "dear", "ha", "hai", "man", "sir"),
    *("theek", "thik", "yaar"),
    *("जी", "हा", "ठीक", "है", "भाई", "ऑर्डर", "आर्डर", "प्लीज", "प्लीज़", "करो", "करें"),
}
# "Kar do" is "do it", but "do kar do" is "make it two".
_KAR_DO = re.compile(
    r"\bkar ?(?:do|lo|de|dena|dijiye|dijiyega)\b|\bkar[dl]o\b"
    r"|(?<!\S)कर ?(?:दो|दीजिए|दीजिये|दें|दे|लो|देना)(?!\S)"
)
# These say how many, so it isn't just a yes or a no: "2 kar do", "yes, two please".
_HOW_MANY = re.compile(
    r"\d|[०-९]|\b(?:two|three|four|five|six|seven|eight|nine|ten|dozen|both|ek|teen|tin|cha+r"
    r"|pa+nch|dono)\b|\bdo (?:kar|order|plates?|chahiye|aur|de|mang)|(?<!\S)(?:दो (?=कर|ऑर्डर|प्लेट)"
    r"|(?:एक|तीन|चार|पांच|पाँच|दोनों)(?!\S))",
)
_THUMBS_UP = re.compile("[👍👌✅✔🙌💯]")
# Less than a yes. It's enough for a dish we suggested, but not to place an order.
_FINE = {
    *("alright", "chalega", "chalo", "continue", "fine", "k", "kk", "ok", "okay", "okey", "okie"),
    *("perfect", "proceed", "theek", "thik"),
}
_WITH_FINE = {*_POLITE, "all", "carry", "go", "good", "hai", "on", "sounds", "that", "the", "with"}
_GO_ON = {"carry on", "go on", "sounds good", "ठीक है", "चलेगा", "ओके", "ठीक", "जी ठीक है"}
# "Review anyway", "add it anyway": they know that it's over their limit.
_ANYWAY = {"anyway", "anyways"}
# A plain no changes nothing, so it needs no model either. "no, make it two" is an edit.
NO = {
    *("no", "n", "nope", "nah", "no thanks", "no thank you", "not yet", "no not yet", "not now"),
    *("nahi", "nahin", "nahi chahiye", "rehne do", "nahi rehne do", "abhi nahi", "mat karo"),
    *("नहीं", "नही", "नहीं चाहिए", "रहने दो", "नहीं रहने दो", "अभी नहीं", "मत करो"),
    *("ना", "नहीं जी", "जी नहीं", "नहीं नहीं", "नहीं नहीं चाहिए", "नो", "नहीं मत करो"),
}
# What the web app's "Review order" button says, so that it needs no model.
CHECKOUT = {
    *("checkout", "check out", "go to checkout", "proceed to checkout", "checkout my order"),
    *("review order", "review my order", "review the order", "preview my order", "review my cart"),
    *("complete my order", "finish my order", "proceed to payment", "proceed to pay", "pay"),
    *("continue", "proceed", "चेकआउट", "चेक आउट", "चेकआउट करो", "चेकआउट कर दो"),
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


def _without(message: str, words: set[str]) -> str:
    return " ".join(word for word in _plain(message).split() if word not in words)


def says_how_many(message: str) -> bool:
    return bool(_HOW_MANY.search(message.lower()))


def is_yes(message: str) -> bool:
    """Not "yes, 2 please", which changes the order, nor "order now?", which only asks."""
    if says_how_many(message) or message.rstrip().endswith("?"):
        return False
    said = _KAR_DO.sub(lambda do: "करदो" if do[0][0] == "क" else "kardo", _plain(message))
    words = {re.sub(r"(.)\1{2,}", r"\1", word) for word in said.split()}  # "yesss"
    in_a_yes = words & _SURE and words <= _SURE | _WITH_A_YES
    if in_a_yes and "do" in words and words & {"haan", "haa", "han", "kardo"}:
        return False  # "haan do" may be two
    return bool(in_a_yes) or _plain(message) in YES or _without(message, _POLITE) in YES


def asks_whether_to(message: str) -> bool:
    """ "Order now?", "yes?": a yes, but with a question mark."""
    return message.rstrip().endswith("?") and is_yes(message.rstrip(" ?"))


def goes_ahead(message: str) -> bool:
    """ "Ok", "ok continue", "sounds good"."""
    words = _words(message)
    if not words:
        return bool(_THUMBS_UP.search(message))
    return bool(words & _FINE) and words <= _FINE | _WITH_FINE or _plain(message) in _GO_ON


def says_anyway(message: str) -> bool:
    words = _words(message)
    about = {"check", "checkout", "continue", "go", "ahead", "out", "place", "proceed", "review"}
    return bool(words & _ANYWAY) and words <= _ANYWAY | about | _TAKING | _FINE | _WITH_A_YES


def is_yes_to_an_order(message: str) -> bool:
    """ "Place it", or "confirm": a yes, but not to "would you like something else?"."""
    return is_yes(message) and bool(re.search("confirm|order|place|ऑर्डर", message.lower()))


def is_no(message: str) -> bool:
    return _plain(message) in NO and not says_how_many(message)


# "Nothing else", "no, that's all", "bas itna hi": they are done choosing.
_ALL_DONE = re.compile(
    r"(?:(?:no|nope|nah|ok|okay|and|but|i|think|genie|ji|yes|nahi|nahin|haan|just|please) )*"
    r"(?:nothing(?: else| more| for now)?|no more|no other|(?:that|thats|that s|this|it)"
    r"(?: is| s| will be| ll be)? (?:all|it|enough)|that will do|(?:i m|im|i am|we re|we are) done"
    r"|bas(?: itna| yahi)?(?: hi)?|itna hi|(?:aur )?kuch (?:aur )?nahin?|aur nahin?|enough|done"
    r"|बस(?: इतना)?(?: ही)?|(?:और )?कुछ (?:और )?नहीं|और नहीं)"
    r"(?: (?:now|for|today|thanks|thank|you|please|ji|bhai|chahiye|hai|genie|चाहिए|जी|है))*"
)


def is_done_choosing(message: str) -> bool:
    return bool(_ALL_DONE.fullmatch(_plain(message)))


# "Hi", "hello again", "good morning, Genie", also in a hurry: "hlo", "hii", "hu". Not "hi, get me a
# dosa".
_GREETING = re.compile(
    r"\W*(?:(?:h[iuy]+|hie|hai|hel*o+|hl+o+|hel+ow|hey+a?|yo|gm|namaste|namaskar"
    r"|good\W+(?:morning|mrng|noon|afternoon|evening|day)"
    r"|नमस्ते|नमस्कार|हैलो|हेलो|हाय)(?:\W+(?:there|again|genie|ji|bhai|जी|भाई))*\W*)+"
    # "Namaskar, kaise ho tum?"
    r"(?:(?:aap |tum |आप |तुम )?(?:kaise|kese|कैसे|केसे) (?:ho|hai|hain|हो|हैं|है)"
    r"(?: aap| tum| आप| तुम)?\W*)?",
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


# "What's the total?", "kul kitna hua?", "कुल कितना हुआ?": nothing but these words, one of them
# from the first line. "Do ka kitna hoga?" asks about two, so "do" alone isn't among them.
_TOTAL = r"total|bill|how much|kul|kitn[ae]|कुल|टोटल|बिल|कितन[ाे]"
_AROUND_IT = (
    r"what(?:['’]?s)?|is|was|the|my|our|it|its|this|that|in|all|for|of|and|so|ok|okay|but|wait|genie"
    r"|please|now|again|tell|show|me|can you|will|be|cost|come|to|amount|price|grand|final|full"
    r"|cart|order|do i|does|have|pay|owe|altogether"
    r"|kya|hai|hain|hua|hue|hoga|honge|bata do|batao|bataiye|mera|sab|sabka|ka|ki|ke|paisa|paise"
    r"|rupaye|toh|aur|ab|bana|dena|lagega|lagenge|milakar"
    r"|क्या|है|हैं|हुआ|हुए|होगा|होंगे|बता दो|बताओ|बताइए|मेरा|मेरे|सब|सबका|का|की|के|पैसा|पैसे|रुपये|रुपए"
    r"|तो|और|अब|बना|देना|लगेगा|लगेंगे|मिलाकर|ऑर्डर|कार्ट|अच्छा|ओके"
)
# Between two words. \W alone would also split Hindi words, at their vowel signs.
_GAP = r"(?:[^\w\u0900-\u097f]|[।॥])"
_ASKS_TOTAL = re.compile(
    rf"{_GAP}*(?:(?:{_AROUND_IT}){_GAP}+)*(?:{_TOTAL})"
    rf"(?:{_GAP}+(?:{_TOTAL}|{_AROUND_IT}))*{_GAP}*",
    re.IGNORECASE,
)


def asks_total(message: str) -> bool:
    return bool(_ASKS_TOTAL.fullmatch(message))


# "the best rated restaurant" is a description, but models have taken it for a name.
_DESCRIPTION = re.compile(
    r"(?:(?:a|any|best|cheapest|closest|famous|fastest|good|highest|me|near|nearby|nearest|one"
    r"|place|popular|rated|rating|rest\w+|some|the|top|your)\W*)+",
    re.IGNORECASE,
)


def is_a_name(restaurant: str) -> bool:
    return not _DESCRIPTION.fullmatch(restaurant.strip())


# Models have taken "dish under 200" or "nice dish" for the name of a dish. Nobody sells one.
_NO_DISH = {
    *SAYS_NOTHING.split(),
    *("any", "below", "best", "budget", "cheap", "dish", "dishes", "item", "items", "less", "max"),
    *("maximum", "one", "option", "options", "rs", "rupees", "than", "top", "under", "within"),
}


def names_a_dish(dish: str) -> bool:
    return not set(re.findall(r"[^\W\d_]+", dish.lower())) <= _NO_DISH


def asks_for_everything(message: str) -> bool:
    """ "Show me everything", "the menu": what they wanted to see before no longer counts."""
    return bool(re.search(r"\b(?:all|everything|men[ue]\w*|sab)\b|मेनू|मेन्यू", message.lower()))


_ASKING = {
    *(
        "a",
        "all",
        "an",
        "any",
        "are",
        "can",
        "could",
        "do",
        "for",
        "get",
        "give",
        "have",
        "i",
        "is",
    ),
    *("let", "me", "of", "ok", "okay", "please", "pls", "plz", "see", "show", "some", "the"),
    *("there", "to", "u", "us", "view", "want", "we", "what", "whats", "which", "would", "you"),
    *("your", "dikha", "dikhao", "hai", "hain", "kya", "batao"),
}


def wants_menu(message: str) -> bool:
    """Only "menu", or "show me the full menu": not of one restaurant, or for something in it."""
    words = _words(message)
    hindi = {"मेन्यू", "मेनू"}
    if words & hindi and words <= hindi | {"दिखाओ", "दिखा", "दो", "दिखाइए", "पूरा", "मुझे", "बताओ"}:
        return True
    about = {"card", "chart", "entire", "full", "menu", "on", "s", "today", "whole", "list", "now"}
    about |= {"available", "check", "complete", "food", "genie", "hi", "hey", "just", "it", "open"}
    about |= {"send", "look", "at", "need", "like", "again", "back", "go", "in", "here"}
    about |= {
        "bhejo",
        "chahiye",
        "dekhna",
        "dikhana",
        "dikhaiye",
        "do",
        "de",
        "ka",
        "mujhe",
        "pura",
    }
    about |= {"poora", "zara", "bhai", "aaj"}
    return "menu" in words and words <= _ASKING | about


# "What else do they have?", "their menu": of the restaurant we were just talking about
_THEIRS = re.compile(
    r"\b(?:they|theirs?|[ui]n(?:ka|ke|ki))\b|\b(?:this|that|same|[ui]si) (?:place|restaurant)\b"
    r"|\bfrom (?:there|them)\b|उनक|इनक"
)


def asks_for_theirs(message: str) -> bool:
    return bool(_THEIRS.search(message.lower()))


_RESTAURANTS = {"cafes", "dhabas", "eateries", "hotels", "joints", "outlets", "restaurants"}
# A message of only these words, and "restaurants", asks which ones there are.
_LISTING = {
    *_ASKING,
    *("around", "available", "best", "by", "choose", "close", "deliver", "delivering", "different"),
    *("find", "from", "good", "here", "how", "in", "list", "listed", "local", "many", "my"),
    *("names", "near", "nearby", "nearest", "now", "open", "options", "or", "other", "others"),
    *("our", "rated", "tell", "that", "these", "today", "top", "who", "with"),
    *("aas", "abhi", "kaun", "kaunse", "ke", "khule", "kon", "konse", "mere", "paas", "saare"),
    *("sab", "sabhi", "sare", "se"),
}


def asks_for_restaurants(message: str) -> bool:
    """The places themselves, to choose one before a dish. Not "dishes from other restaurants"."""
    dishes = {"dish", "dishes", "eat", "food", "item", "items", "khana", "menu", "menus"}
    words = _words(message)
    return bool(words & _RESTAURANTS and not words & dishes) or "रेस्टोरेंट" in message


def wants_restaurant_list(message: str) -> bool:
    """Plainly that, so it needs no model: "list me all restaurants", "restaurants near me"."""
    words = _words(message)
    named = words & {*_RESTAURANTS, "places"} or {"list", "restaurant"} <= words
    return bool(named) and words <= _LISTING | _RESTAURANTS | {"places", "restaurant"}


def asks_to_cancel(message: str) -> bool:
    """ "Cancel my order", "cancel #12". "Cancel it" may be about anything."""
    words = message.lower()
    cancels = re.search(r"\bcancel|\bradd\b|रद्द|कैंसल|कैंसिल", words)
    return bool(cancels and re.search(r"\border|#? ?\d+|ऑर्डर|आर्डर", words))


def asks_to_empty(message: str) -> bool:
    words = (
        r"\b(?:empty|clear|remove|delete|discard|scrap|reset|start (?:over|again|afresh)|take|drop"
        r"|hata\w*|khali|nikal\w*|cancel)\b|खाली|हटा|निकाल"
    )
    return bool(re.search(words, message.lower()))


# "I'm vegetarian" is in app/core/memory.py. These say it of the whole order.
_ABOUT_A_DIET = {
    *("a", "actually", "all", "am", "and", "be", "but", "eat", "everything", "food", "for", "from"),
    *("i", "is", "it", "jain", "keep", "m", "make", "me", "must", "no", "now", "ok", "on", "only"),
    *(
        "order",
        "please",
        "pure",
        "should",
        "sorry",
        "strictly",
        "the",
        "this",
        "to",
        "today",
        "veg",
    ),
    *("vegetarian", "want", "wants", "whole", "my", "oh", "also", "non", "nonveg", "meat", "eats"),
    *("hai", "hona", "chahiye", "sirf", "khana", "sab", "शाकाहारी", "जैन", "वेज", "सिर्फ़", "खाना"),
}


def sets_a_diet(message: str) -> bool:
    """ "And Jain, actually", "make it all veg": of what is in the cart too. Not "what veg dishes do
    you have?", nor "a veg starter for my wife"."""
    return _words(message) <= _ABOUT_A_DIET


def without_what(message: str) -> str:
    """ "The rice", in "the usual but without the rice"."""
    text = message.lower()
    after = re.search(
        r"\b(?:without|except|excluding|minus|leave out|skip|remove|drop|not|no)\b(.*)", text
    )
    before = re.search(r"([\w\s\u0900-\u097f]+?)(?: (?:ke )?(?:bina|chhod\w*)\b| के बिना)", text)
    return after[1] if after else before[1] if before else ""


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
    if "".join(words) in "".join(said):  # "butterchicken"
        return True
    return any(difflib.get_close_matches(word, said, n=1, cutoff=0.75) for word in words)


def leaves_open(message: str) -> bool:
    """ "A dosa or an idli", or "an idli if there's no dosa": they don't want all of them."""
    words = r"\b(?:or|either|whichever|if|else|otherwise|ya|agar|warna)\b"
    hindi = r"(?<!\S)(?:या|अगर|वरना)(?!\S)"  # whole words: "क्या" is another one
    return bool(re.search(f"{words}|{hindi}", message.lower()))


def _without_lifted_limits(message: str) -> str:
    """Without "no limit" and the like."""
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
    rest = _without_lifted_limits(message)
    if _words(rest) & _ANYWAY:  # "review" alone may be about a restaurant's reviews
        return _without(rest, _ANYWAY | _POLITE) in CHECKOUT | {"review"}
    return _plain(rest) in CHECKOUT or _without(rest, _POLITE) in CHECKOUT


def picked_place(message: str, names: list[str]) -> str | None:
    """The restaurant a short answer takes from the list just shown: "2", or its name."""
    if not names:
        return None
    # With the numbers: Dosa Junction 7 isn't Dosa Junction 97.
    said = " ".join(re.findall(r"\d+|[a-z]+|[\u0900-\u0963]+", message.lower()))
    # What the web app sends in a chat in Hindi
    said = said.removesuffix(" का मेन्यू दिखाओ").removesuffix(" ka menu dikhao")
    said = re.sub(r"^(?:show (?:me )?)?(?:the )?menu of ", "", said)
    for name in names:
        if said == name.lower():
            return name
    called = [name for name in names if said == re.sub(r" \d+$", "", name.lower())]
    if called:  # two with the same name: the question is which
        return called[0] if len(called) == 1 else None
    picked = [] if is_yes(message) else choices(message, len(names))
    return names[picked[0]] if len(picked) == 1 else None


# "any", "you choose": take the first of the dishes we offered.
_ANY = {
    *("any", "anyone", "anything", "bhi", "choice", "choose", "decide"),
    *("pick", "up", "whatever", "whichever"),
}
# "Suggest one", "surprise me": show us one, which isn't the same as taking it.
_SUGGEST = {"recommend", "recommendation", "recommendations", "suggest", "suggestions", "surprise"}
_FILLER = {
    *SAYS_NOTHING.split(),
    *("fine", "one", "option", "options", "should", "this", "time", "today", "works", "your"),
}
# "Something which fits me" is something, and says nothing about what.
_FOR_THEM = re.compile(
    r"\b(?:(?:which|that|what|who) )?(?:will |would |might |may )?"
    r"(?:fits?|suits?|suitable|works|(?:is )?(?:good|best|right)) (?:for )?(?:me|us|my taste)\b"
)
# "2", "no. 2", "the second one", "dusra wala". Not "two", which may be how many.
_ENGLISH_ORDINALS = {
    **{"first": 1, "second": 2, "third": 3, "fourth": 4},
    **{"fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8},
}
_ORDINALS = {
    **_ENGLISH_ORDINALS,
    **dict.fromkeys(("pehla", "pehli", "पहला", "पहली"), 1),
    **dict.fromkeys(("doosra", "doosri", "dusra", "dusri", "दूसरा", "दूसरी"), 2),
    **dict.fromkeys(("teesra", "teesri", "tisra", "tisri", "तीसरा", "तीसरी"), 3),
}
_NUMBER = rf"(?:\d{{1,2}}|{'|'.join(_ORDINALS)})(?:st|nd|rd|th)?"
_CHOICE = re.compile(
    r"(?:(?:add|dish|dishes|get|i|item|items|ll|no|number|numbers|ok|okay|option|options|order|take"
    r"|the|want)\W+|#)*"
    rf"(?P<numbers>{_NUMBER}(?:(?:\s*(?:,|&|\+|\band\b|\baur\b|और)\s*)+(?:the |#)?{_NUMBER})*)"
    r"(?:\W+(?:one|ones|option|please|to|in|my|the|cart|wala|wali|me|mein|daalo|dalo|daal|dal|do"
    r"|de|dedo|dena|kar|karo|add|jodo|chahiye|वाला|वाली"
    r"|कार्ट|में|डालो|डाल|दो|कर|करो|ऐड|जोड़|जोड़ो|दे|दीजिए|चाहिए|प्लीज))*\W*"
)


def _words(message: str) -> set[str]:
    return set(_plain(message).split())


def _spelled_out(message: str) -> str:
    """ "The first two" are "the #1 and #2"."""
    few = {"two": "#1 and #2", "2": "#1 and #2", "three": "#1, #2 and #3", "3": "#1, #2 and #3"}
    return re.sub(r"\bfirst (two|2|three|3)\b", lambda found: few[found[1]], message.lower())


def leaves_it_to_us(message: str) -> bool:
    """ "Surprise me", "pick one for me", "suggest something": and no word about what."""
    if re.search(r"\d\d", message):  # "up to 700" is a limit, and not "up to you"
        return False
    words = _words(_FOR_THEM.sub(" ", _plain(message)))
    return bool(words & (_ANY | _SUGGEST)) and words <= _ANY | _SUGGEST | _FILLER


def wants_one(message: str) -> bool:
    """ "Surprise me" and "suggest one", but not "suggest something"."""
    return bool(_words(message) & {*_ANY, "one", "surprise"})


def choices(message: str, count: int) -> list[int]:
    """Which of `count` numbered options a short answer takes, starting at 0: "2", "1 and 3". A yes
    takes the only one, but from several it doesn't say which."""
    words = _words(message)
    if count == 1 and (is_yes(message) or words & {"choose", "pick"}):
        return [0] if is_yes(message) else []  # "pick one for me", once more
    if leaves_it_to_us(message) and not words & _SUGGEST:
        return [0]
    if count == 2 and words & {"both", "dono"} and words <= _TAKING | {"both", "dono", "of"}:
        return [0, 1]
    match = _CHOICE.fullmatch(_spelled_out(message).strip())
    if not match or count < 2:
        return []
    said = re.findall(rf"\d+|{'|'.join(_ORDINALS)}", match["numbers"])
    numbers = [_ORDINALS.get(number) or int(number) for number in said]
    if not all(1 <= number <= count for number in numbers):
        return []
    return [number - 1 for number in dict.fromkeys(numbers)]


def numbers_said(text: str, count: int) -> list[int]:
    """Which of `count` numbered options a question is about, starting at 0: "is the 2nd one
    spicy?", "number 3". A bare number may be anything, such as a price."""
    words, found = ["", *re.findall(r"[^\s.,;:!?()]+", _spelled_out(text)), ""], []
    for before, word, after in zip(words, words[1:], words[2:], strict=False):
        its_place = before == "the" or after in ("one", "dish", "option")  # not "first of all"
        digits = re.fullmatch(r"(#?)(\d{1,2})(st|nd|rd|th)?", word)
        if digits and (digits[1] or digits[3] or before in ("no", "number", "option", "dish")):
            found.append(int(digits[2]))
        elif word in _ORDINALS and (its_place or word not in _ENGLISH_ORDINALS):
            found.append(_ORDINALS[word])
        elif word == "last" and after in ("one", "dish", "option"):
            found.append(count)
    return [number - 1 for number in dict.fromkeys(found) if 1 <= number <= count]


# "Add it to my cart", "I'll take that one", "isko add kar do": the dish just shown, not by name.
_TAKE = {
    *("ad", "add", "book", "buy", "get", "have", "order", "put", "take", "want"),
    *("daal", "daalo", "dal", "le", "lo", "mangao", "mangwa", "mangwao"),
    *("ऐड", "ऑर्डर", "आर्डर", "मंगवा", "डाल"),
}
_TAKING = {
    *_TAKE,
    *("a", "and", "bag", "basket", "can", "cart", "could", "for", "i", "in", "into", "it", "just"),
    *("ll", "me", "my", "now", "of", "ok", "okay", "one", "please", "pls", "plz", "same", "sure"),
    *("anyway", "that", "the", "them", "then", "this", "to", "will", "yeah", "yes", "you"),
    *("de", "do", "ise", "isko", "kar", "karo", "main", "mein", "wahi", "ye", "yeh", "yahi"),
    *("इसे", "इसको", "कर", "करो", "कार्ट", "दो", "में", "यह", "ये", "वही"),
}


def takes_it(message: str) -> bool:
    words = _words(message)
    return bool(words & _TAKE) and words <= _TAKING


_TURNS_DOWN = re.compile(
    r"\bnot\b|\b(?:do|does|did|is|are|ca|wo|would|should)n['’]?t\b"
    r"|\b(?:except|besides|other than|(?:something|anything|one) (?:like|similar))\b"
    r"|\bnahin? chahi?y?e\b|नहीं चाहिए"
)


def turns_down(message: str) -> bool:
    """ "Not the paneer one", "something like the second one": it names a dish, but doesn't take
    it."""
    return bool(_TURNS_DOWN.search(message.lower()))


def takes_from(message: str, place: str) -> bool:
    """ "The one from Grill Co 43", or just its name: an answer to "which one would you like?"."""
    name = rf"(?<!\w){re.escape(place.lower())}(?!\w)"
    rest, found = re.subn(name, " ", message.lower())
    return bool(found) and _words(rest) <= _TAKING | {"at", "from", "se", "wala", "wale", "wali"}


_MOST = {
    **dict.fromkeys(("cheapest", "lowest", "sasta", "saste", "sasti"), "price"),
    **dict.fromkeys(("fastest", "quickest", "soonest"), "eta_minutes"),
    **dict.fromkeys(("best", "highest", "top"), "rating"),
}


def picks_by(message: str) -> str | None:
    """ "The cheapest one", "add the fastest": what decides which of the dishes shown it is."""
    words = _words(message)
    by = {_MOST[word] for word in words & _MOST.keys()}
    about = {*_MOST, "price", "priced", "rated", "sabse", "wala", "wali"}
    return by.pop() if len(by) == 1 and words <= _TAKING | about else None


def asks_which_is(message: str) -> str | None:
    """ "Which one is the cheapest?", about the dishes shown."""
    words = _words(message)
    by = {_MOST[word] for word in words & _MOST.keys()} - {"rating"}
    around = {
        "which",
        "what",
        "whats",
        "s",
        "is",
        "are",
        "one",
        "dish",
        "the",
        "of",
        "them",
        "these",
    }
    around |= {
        "those",
        "in",
        "price",
        "kaun",
        "kaunsa",
        "sa",
        "si",
        "hai",
        "sabse",
        "and",
        "so",
        "ok",
    }
    asks = words & {"which", "what", "whats", "kaun", "kaunsa"}
    return by.pop() if asks and len(by) == 1 and words <= around | _MOST.keys() else None


def orders_the_rest(message: str) -> bool:
    """ "No thanks, place the order", "ok order it": the cart as it is."""
    rest = re.sub(r"^\W*(?:no|nope|nah|nahi)\b\W*(?:thanks|thank you)?\W*", "", message.lower())
    return is_yes_to_an_order(rest)


def sorted_by(message: str) -> str | None:
    """What has to come first in a list, if they say so: the lowest price or the shortest time."""
    message = message.lower()
    if re.search(r"\b(?:cheap\w*|lowest|affordable|sast[aei])\b|सस्त", message):
        return "price"
    if re.search(r"\b(?:fast(?! food)|faster|fastest|quick\w*|soonest)\b", message):
        return "eta_minutes"
    return None


def wants_best(message: str) -> bool:
    """ "The best butter chicken", "the top rated ones"."""
    words = r"\b(?:best|top|highest|(?:well|better) rated)\b|\bsabse ac+h+[aei]\b|सबसे अच्छ"
    return bool(re.search(words, message.lower()))


# "Show more", as the button under a long list says, and "any other options?": more of the same.
_MORE = {"more", "next", "other", "others"}
# "Anything else?" may be anything, and "something different" even has to be.
_ELSE = {"alternative", "alternatives", "another", "else"}
_DIFFERENT = {"different", "new"}
_ABOUT_OTHERS = {
    *_ASKING,
    *("also", "anything", "but", "dishes", "dish", "food", "got", "hmm", "items", "like"),
    *("no", "nope", "not", "nothing", "one", "ones", "options", "option", "or", "recommend"),
    *("something", "suggest", "suggestions", "than", "that", "these", "this", "those", "try"),
    *("aur", "bhi", "koi", "kuch", "kuchh", "dusra", "doosra", "dikhaiye"),
    *("does", "from", "their", "them", "they"),
}


def is_more(message: str) -> bool:
    words = _words(message)
    if words <= _MORE | _ABOUT_OTHERS and words & _MORE:
        return True
    return _plain(message) in {"aur dikhao", "aur dikha do", "और दिखाओ", "और दिखा दो"}


def asks_for_something_else(message: str) -> bool:
    """ "Anything else?", "no, something different", and nothing about what."""
    words = _words(message)
    if {"can", "do", "you"} <= words:  # "what else can you do?" is about us, not about food
        return False
    return bool(words & (_ELSE | _DIFFERENT)) and words <= _ELSE | _DIFFERENT | _ABOUT_OTHERS


def wants_change(message: str) -> bool:
    return bool(_words(message) & _DIFFERENT)


def wants_others(message: str) -> bool:
    """ "Something else", "any others?": not what we just showed."""
    words = r"\b(?:more|else|others?|another|different|next|aur|doosr[aei]|dusr[aei])\b|और|दूसर"
    return bool(re.search(words, message.lower()))


def goes_on(message: str) -> bool:
    """ "Cheaper ones?", "any others?": about what we just showed. "Something else" isn't."""
    other = wants_others(message) and not re.search(r"\b(?:else|different)\b", message.lower())
    return other or sorted_by(message) is not None
