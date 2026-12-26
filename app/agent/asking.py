"""Whether a message asks for food, or only to see it.

"Show me butter chicken" must never put one in the cart, and models can't be trusted to tell
that from "get me butter chicken". So words decide, and when they leave it open, Genie shows the
dishes and lets the user choose.
"""

import re

from app.agent.wording import mentions

_COUNT = (
    r"(?:(?:[1-9]|[1-4]\d|50)|one|two|three|four|five|six|seven|eight|nine|ten|twelve|dozen|couple"
    r"|ek|do|teen|tin|cha+r|pa+nch|chhe|saat|aath|nau|das"
    r"|एक|दो|तीन|चार|पांच|पाँच|छह|सात|आठ|नौ|दस)(?![^\s,.;:!?])"
)
# "Top 3", "5 different desserts" and "30 minute biryani" don't say how many to order.
_OTHER_COUNTS = (
    r"(?! ?(?:min|minutes?|mins|rs|rupees?|rupaye|km|stars?|best|top|different|kinds?|types?"
    r"|options?|dishes|items|restaurants|places|up|you|u|they|we)\b)"
)

# They want to look, ask or compare.
_LOOKS = re.compile(
    r"\b(?:show|see|view|browse|explore|compare|find|search(?:ing)?|suggest|recommend|display|tell"
    r"|check|know|menus?|suggestions?|recommendations?|ideas|options|choices"
    r"|look(?:ing)? (?:for|at|through|around)|how (?:much|many|long|spicy)|(?:price|cost) of"
    r"|(?:a|give me|the) list of|list (?:all|the|of)|(?:if|whether) (?:you|they|there)"
    r"|have you got)\b"
    # Questions: "is there", "do you have", "any butter chicken?", "will you deliver"
    r"|^(?:(?:and|so|ok|okay|hi|hey|hello|please|but|then|well) )*(?:what|which|where|who|how|why"
    r"|when|is|are|was|does|did|do (?:you|u|they|we|i|any)|any|got|list|(?:will|would) you deliver"
    r")\b"
    # "dikhao", "batao", "kya hai", "milega?", and the same in Hindi letters
    r"|\b(?:dikha|dekh|bata|sujha)\w*"
    r"|\b(?:kya|milega|milegi|milta|milti|kitn[aei]|k[ao]?un ?s[aei]\w*|kon ?s[aei]\w*)\b"
    r"|दिखा|देख|बता|सुझा|क्या|मिलेग|मिलत|कितन|कौन|मेन्यू|मेनू"
)
# "Don't add it yet", "add mat karo"
_NOT_YET = re.compile(
    r"\b(?:don['’]?t|do not|not|never|without|no need to) (?:\w+ ){0,2}?"
    r"(?:add|adding|order|ordering|buy|put|get)\b"
    r"|\b(?:add|order) (?:mat|nahin?)\b|(?:ऐड|ऑर्डर|आर्डर) (?:मत|नहीं)"
)
# "Order whatever you recommend" leaves the choice to us. It doesn't ask for a recommendation.
_AS_YOU_LIKE = re.compile(
    r"(?:\b(?:whatever|anything|something|whichever)|(?<=\S )(?:what|one|the one))"
    r"(?: that| dish| one)? "
    r"(?:you|u|they|the chef|is|'s|looks)(?: would| 'd)? "
    r"(?:recommend|suggest|like|think|have|got|good|best|available|nice|popular)\w*"
)
# These ask for food, whatever it is: "order something spicy", "get me a light lunch".
_ORDERS = re.compile(
    r"\b(?:add|ad|oder|ordr|odrer|oredr|ordar|buy|purchase|book|bring|send|deliver|grab|fetch|get"
    r"|put|reorder|(?:place|make) an order)\b"
    # Not the noun: "my last order", "the order was cold"
    r"|\b(?<!my )(?<!the )(?<!last )(?<!this )(?<!that )(?<!an )(?<!our )(?<!your )(?<!in )"
    r"(?<!first )(?<!previous )order\b(?! (?:was|is|has|had|status|history|number|id)\b)"
    r"|\b(?:i|we)(?:['’]?ll| will) (?:have|take|go (?:for|with)|do|try)\b"
    r"|\b(?:can|could|may) (?:i|we) (?:have|take|try)\b"
    r"|\blet(?:['’]?s| me| us) (?:have|take|go (?:for|with)|do|try)\b"
    r"|\b(?:to|in|into) (?:my |the )?(?:cart|basket|bag)\b|\bcart (?:me|mein|main|mai)\b"
    # "mangwa do", "laga do", "bhej do", "khila do", "daal do", "le lunga". "Add kar do" has "add".
    r"|\bman?g(?:w|v)?a(?:o|iye|na|ni|do|de|dijiye|lo)?\b"
    r"|\b(?:laga|la|bhej|bhijwa|khila|daal|dal|kar|le) ?(?:do|de|dena|dijiye|lo|aao|aana)\b"
    r"|\b(?:bhejo|khilao|lagao|daalo|karo|lao)\b"
    r"|\b(?:lunga|lungi|loonga|loongi|lenge|khaunga|khaungi|khayenge)\b"
    r"|ऐड|एड कर|जोड़|ऑर्डर|आर्डर|मंगवा|मँगवा|मंगा|मँगा|भेज|खिला|लगा दो|डाल दो|डालो|ला दो|लाओ|कर दो"
    r"|लूंगा|लूँगा|लूंगी|लूँगी|लेंगे"
)
# These do only next to the name of a dish: "I want butter chicken", "two dosas", "a coke as well".
# "Something sweet please" is still open, so that gets a list.
_WANTS = re.compile(
    r"\b(?:want|wants|wanna|need|needs|give|gimme|please|plz|pls|also|too|as well|another|plus)\b"
    r"|\b(?:i|we)(?:['’]?d| would) (?:like|love)\b"
    rf"|(?:^|\b(?:and|aur|plus|with) |और |[,+&] ?){_COUNT}{_OTHER_COUNTS} \S"
    rf"|\bfor (?:a )?{_COUNT}{_OTHER_COUNTS}|\b(?:x ?\d{{1,2}}|\d{{1,2}} ?x)\b"
    r"|(?:^|[,.!] ?)(?:and|aur)\b|(?:^|[,.!] ?)और "
    r"|\b(?:chahiy?e|chaiye|chahie|chahiya|mangta|bhi|dedo|dijiye)\b|\bde ?(?:do|dena|dijiye)\b"
    r"|\bkhan[ai] (?:hai|he|h)\b|चाहिए|दे दो|दीजिए|खाना है|खानी है|भी(?!\S)"
)
# One dish for another. Only means something with a cart.
_SWAPS = re.compile(
    r"\b(?:swap|replace|instead|change|switch|exchange|rather|make (?:it|that|them|the))\b"
    r"|\b(?:ki jagah|ke badle|ke bajay|badal\w*)\b|की जगह|के बदले|बदल"
)
_REMOVES = re.compile(
    r"\b(?:remove|delete|drop|cancel|without|take (?:\w+ ){0,4}(?:out|off|away))\b"
    r"|\b(?:hata|nikal|nikaal)\w*|हटा|निकाल"
)
# These want a list. "Is the dosa spicy?" and "any nuts in it?" want an answer.
_SEES = re.compile(
    r"\b(?:show|see|view|browse|find|search|options|list)\b"
    r"|\b(?:do you (?:have|sell|serve)|have you got|(?:is|are) there|any)\b(?!.*\b(?:in|inside)\b)"
    r"|\b(?:dikha\w*|milega|milegi|hai kya)\b|दिखा|मिलेग"
)
_IDEAS = re.compile(
    r"\b(?:suggest\w*|recommend\w*|ideas?|surprise)\b|\bwhat should (?:i|we)\b"
    r"|\bwhat(?:['’]?s| is) (?:good|best|nice|popular)\b|\bkya kha\w*|\bsujha\w*|सुझा|क्या खा"
)
# "Which one is the mildest?", "do any of them have nuts?", "inme se kaun sa accha hai?"
_ABOUT_THESE = re.compile(
    r"\bwhich (?:ones?|is|has|of (?:these|those|them|the))\b"
    r"|\b(?:of|between|among) (?:these|those|them)\b"
    r"|\binme\w*\b|\bk[ao]?un ?s[aei] (?:wal[aei]|ac+h+a|best|sabse)\b|इनमें|इन में"
)
_FOR_HOW_MANY = re.compile(
    rf"\bfor (?:a |us )?{_COUNT}{_OTHER_COUNTS}"
    rf"|(?:^|\s){_COUNT} (?:of us|log|logo|logon|people|persons?|friends|plates?|portions?|लोग\S*)"
)


def _plain(message: str) -> str:
    return " ".join(message.lower().split())


def _clauses(message: str) -> list[str]:
    """ "Show me butter chicken" and "add it" are two, joined or not."""
    text = _AS_YOU_LIKE.sub(" ", _plain(message))
    joined = r"[.,;:!?]+| (?:and|then|but|aur|phir|lekin|और|फिर|लेकिन) (?=\S)"
    return [clause.strip() for clause in re.split(joined, text) if clause.strip()]


def _is_look(clause: str) -> bool:
    return bool(_LOOKS.search(clause) or _NOT_YET.search(clause))


def asks_to_look(message: str) -> bool:
    return any(_is_look(clause) for clause in _clauses(message))


def asks_to_see(message: str) -> bool:
    return bool(_SEES.search(_plain(message)))


def asks_about_these(message: str) -> bool:
    """ "Which one do you recommend?": of the dishes just shown, not of all there are."""
    return bool(_ABOUT_THESE.search(_plain(message)))


def asks_for_ideas(message: str) -> bool:
    """ "What do you recommend?": a few good ones will do, not everything there is."""
    return bool(_IDEAS.search(_AS_YOU_LIKE.sub(" ", _plain(message))))


def asks_for_it(message: str, dishes: list[str] | tuple[str, ...] = ()) -> bool:
    """Whether they want something put in the cart. `dishes` are the ones the message names."""
    clauses = _clauses(message)
    looks = [number for number, clause in enumerate(clauses) if _is_look(clause)]
    for number, clause in enumerate(clauses):
        if number in looks or not _ORDERS.search(clause):
            continue
        # "Show me butter chicken and add it" asks for it, "I want to order, show me options" not.
        if not looks or number > looks[-1] or any(mentions(clause, dish) for dish in dishes):
            return True
    return bool(dishes) and not looks and bool(_WANTS.search(_plain(message)))


def asks_to_swap(message: str) -> bool:
    """ "A dosa instead", "make it veg". Not "show me something milder instead"."""
    return any(_SWAPS.search(c) and not _is_look(c) for c in _clauses(message))


def asks_to_remove(message: str) -> bool:
    return bool(_REMOVES.search(_plain(message)))


def says_for_how_many(message: str) -> bool:
    """ "Dinner for two". In "show me 5 desserts", the number is how many to show."""
    return bool(_FOR_HOW_MANY.search(_plain(message)))
