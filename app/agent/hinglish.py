"""English, Hindi and Hinglish (Hindi in English letters), the only languages Genie answers in:
which one a text is in, if any, and how to write Hinglish."""

import re

# Words that English doesn't have, and that aren't the name of a dish. "bhai", "ji" and "namaste"
# say too little: people put them into English too.
_HINDI_WORDS = (
    "aaj aap aapka aapke aapki aapko abhi accha achcha acchi achchi acche achchhe acha achha achhi "
    "agar andar aur badal badle bagair baare batao bata bataiye batana bahut bahot bhej bhejo bhi "
    "bhook bhookh bhool bina chahie chahiye chahiya chaiye chahta chahti chalega chalo daalo dalo "
    "dedo dena dijiye dikha dikhao dikhaiye dikhaye dono doosra doosri dusra dusri ek haan han haa "
    "hai hain hata hatao hoon hu hum hume hame humko inka inme inmein iska iske iski isko ise "
    "itna jaldi jo kaam kaise kahan kam kar kardo karke karna karni karo karte kaun kaunsa kaunsi "
    "kaunse kha khao khaana khana khane khaunga khaungi khila khilao kis kiska kitna kitne kitni "
    "koi konsa konsi kripya kuch kuchh kya kyu kyun lagi laga lagao lao lekin lena lijiye loonga "
    "lunga lungi maine mangana mangao mangwa mangwao mangwana mat matlab mein mera mere meri "
    "meetha meethi meetha mitha mila milega milegi milta muje mujhe mujhko mujhse nahi "
    "nahin nai nhi nikal nikalo paas pasand pehla pehli pehle phir rehne rakho saath sab sabse "
    "sasta saste sasti sirf teekha teekhi tikha tikhi teesra teesri thik theek thoda thodi "
    "tum unka usko wahi wala wale wali woh yahan yahi yeh zyada jyada "
    "ka ke ki ko se"
)
_HINDI = frozenset(_HINDI_WORDS.split())
# Words that make a message English. Loanwords such as "menu", "order", "add" and "please" don't.
_ENGLISH_WORDS = (
    "a about actually all allergic am an and another any anything are around ask at be been "
    "before best better between buy by can cheaper cheapest choose could did different do does "
    "don down eat else ever every everything find for from get give go good got had has have hello "
    "help hey him his how hungry i if in instead into is it its just know less let like list ll "
    "look looking love m make many maybe me more most much my near need never new no not nothing "
    "of on one ones only or other our out over place put re really recommend remove s same second "
    "see share should show some something suggest sure take tell than thank thanks that the their "
    "them then there these they thing think this those to today too top track try two under up us "
    "usual ve very want was we were what when where which who why will with within without would "
    "yes you your"
)
_ENGLISH = frozenset(_ENGLISH_WORDS.split())
# Of both: "do", "me", "to" and "is" are Hindi too, so next to Hindi words they don't count.
_BOTH_WORDS = "a all am and do hi i in is it list m me more no on or out s sure the to us"
_BOTH = frozenset(_BOTH_WORDS.split())


def language_of(text: str) -> str | None:
    """English, Hinglish or Hindi. None if it could be any: a number, "ok", the name of a dish."""
    if re.search(r"[\u0900-\u0963\u0971-\u097f]", text):
        return "Hindi"
    words = re.findall(r"[a-z]+", re.sub(r"\b(?:chow|lo) mein\b", " ", text.lower()))
    hindi = sum(word in _HINDI for word in words)
    english = [word for word in words if word in _ENGLISH]
    # One Hindi word in an English sentence is no change of language, nor the other way round.
    others = sum(word not in _BOTH for word in english)
    if hindi > others or hindi == others >= 2:
        return "Hinglish"
    return "English" if english or hindi else None


# Small words of the languages that a model slips into, or that visitors may try. Not the ones that
# English, Hinglish or menus have too, such as "die", "me", "se", "con" and "alla".
_FOREIGN_WORDS = (
    # Italian
    "ancora anche ciao che chi cosa cuore della delle degli dei del di e è ecco gli grazie "
    "giovane il io la le lo ma mangiare mio molto nel nella non notte oggi per perché più pronto "
    "questa questo sei sempre sono stai sulla tua tuo tutto tutti un una uno vuoi benvenuto "
    "buongiorno buonasera cibo stasera fame voglio vorrei dammi"
    # Spanish and Portuguese
    " amigo dame aquí buenas buenos bienvenido comida con cómo cuando de el ella en es esta está "
    "estás "
    "este estoy gracias hambre hola hoy los las lista listo más mi mucho muy noche nada para pero "
    "por porque qué que quiero quieres quisiera si sí siempre soy su también tengo tiene tienes "
    "tu todo tus una unos y yo você não uma muito obrigado bom dia boa noite estou com fome olá "
    "fica está seu sua eu quero"
    # French
    " au aujourd aux avec bonjour bonsoir bienvenue ce cette chez dans des du elle est et êtes "
    "faim ici il ils je jour les leur mais manger merci moi mon ne nous nuit où ou pas plus pour "
    "quel quelle qui quoi salut suis sur ton toi toujours tout très tu une veux voici voilà votre "
    "vos vous voudrais ventre"
    # German and Dutch
    " aber alles auch auf aus bei bin bist das dass dein deine dem den der dich dir du ein eine "
    "einen er es essen für ganz guten habe haben hallo heute hunger ich ihr immer ist ja jetzt "
    "kein mein meine mich mir mit möchte morgen nacht nicht noch nur oder schon sehr sich sie sind "
    "über uns und vom von wie willkommen wir wird wo wünsche wünsch zu zum zur het een ik jij je "
    "niet voor wat welkom goedemorgen honger"
)
_FOREIGN = frozenset(_FOREIGN_WORDS.split()) - _HINDI - (_ENGLISH - _BOTH)
_HELLO = {"ciao", "hola", "bonjour", "bonsoir", "salut", "buongiorno", "buonasera", "olá", "merci"}
# Marathi and Nepali have the letters of Hindi.
_NOT_HINDI = {"आहे", "आहेत", "आणि", "तुम्ही", "मला", "काय", "नाही", "तुमच्या", "छ", "छन्", "तपाईं"}
_SCRIPT = re.compile(r"[^\W\d_a-zA-Z\u00c0-\u024f\u0900-\u097f]")
_END = re.compile(r"(?<=[.!?…।])\s+|\n+")


def is_foreign(text: str) -> bool:
    """In a language that isn't one of ours, as far as its letters and small words tell."""
    if _SCRIPT.search(text) or set(re.findall(r"[\u0900-\u0963]+", text)) & _NOT_HINDI:
        return True
    words = re.findall(r"[^\W\d_]+", text.lower())
    foreign = sum(word in _FOREIGN for word in words)
    ours = sum(word in _ENGLISH - _BOTH or word in _HINDI for word in words)
    return foreign >= 2 and foreign > ours or bool(set(words) & _HELLO) and not ours


def is_ours(text: str, language: str, or_english: bool = False) -> bool:
    """Whether a model's words are in the language we asked for. If in doubt they aren't: there is
    always a sentence of our own. `or_english`: because hindi.py turns that."""
    for sentence in _END.split(text):
        if is_foreign(sentence):
            return False
        if language == "English" and language_of(sentence) in ("Hindi", "Hinglish"):
            return False
        # A sentence of any length has a small word that we know. Names have a capital.
        words = re.findall(r"(?<![^\W\d_])[^\W\d_A-Z][^\W\d_]*", sentence)
        if (
            language_of(sentence) != "Hindi"
            and len(words) >= 5
            and not any(map(_is_known, re.findall(r"[^\W\d_]+", sentence.lower())))
        ):
            return False
    found = language_of(text)
    if or_english and found == "English":
        return True
    return found == language or found is None and language != "Hindi"


def _is_known(word: str) -> bool:
    small = {"a", "am", "do", "i", "in", "is", "m", "me", "no", "on", "s", "so"}  # elsewhere too
    known = word in _HINDI or word in _ENGLISH - small
    return known or bool(re.search(r"..(?:ing|ed|ly)$", word))


# Every word that hindi.py writes. Where people say the English word, it's that.
_PAIRS = (
    "अंडा anda|अंदर andar|बनने banne|अक्सर aksar|अगर agar|अच्छी acchi|अनुमान estimate|अपनी apni|अपने apne|"
    "अब ab|अभी abhi|आ aa|आएगा aayega|आगे aage|आता aata|आप aap|आपका aapka|आपकी aapki|"
    "आपके aapke|आपको aapko|आपने aapne|आया aaya|इंडियन Indian|इतना itna|इनमें inme|इस is|"
    "इसकी iski|इसके iske|इसमें isme|इसलिए isliye|इससे isse|इसे ise|उसका uska|उसमें usme|"
    "उससे usse|ऊपर upar|एक ek|एगेटेरियन eggetarian|एलर्जी allergy|ऐसा aisa|ऑर्डर order|"
    "और aur|कभी kabhi|कम kam|कर kar|करके karke|करने karne|करीब kareeb|कह keh|कहा kaha|"
    "कहिए kahiye|का ka|कार्ट cart|कि ki|किया kiya|किस kis|किसी kisi|की ki|कीजिए kijiye|"
    "कुछ kuch|कुल kul|के ke|को ko|कोई koi|कोशिश koshish|कौन kaun|क्या kya|खाते khaate|"
    "खाना khana|खाने khane|खाली khaali|खुला khula|खुले khule|खुलेगा khulega|खुशी khushi|"
    "गई gayi|गया gaya|चलेगा chalega|चाइनीज़ Chinese|चाहिए chahiye|चीज़ें cheezein|चीज़ cheez|लिखी likhi|"
    "चुका chuka|चुके chuke|चुनिए chuniye|चेकआउट checkout|छिपाई chhupayi|छोड़ chhod|"
    "जगह jagah|जब jab|जल्दी jaldi|ज़रा zara|ज़्यादा zyada|जा ja|जाएगा jayega|"
    "जाएगी jayegi|जाओ jao|जाता jaata|जानकारी jaankari|जिनके jinke|जिनी Genie|जैन Jain|"
    "जैसे jaise|जो jo|जोड़ jod|जोड़ना jodna|ट्रैक track|ठीक theek|डाइट diet|डाल daal|"
    "डालिए daaliye|डिलीवरी delivery|डिश dish|डेमो demo|तक tak|तरह tarah|तीखा teekha|"
    "चैट chat|वीगन vegan|होना hona|ज़रूरी zaroori|"
    "तीखी teekhi|तेज़ tez|तैयार taiyaar|तो toh|था tha|दाम daam|दिखाई dikhayi|"
    "दिखाओ dikhao|दिया diya|दूँ doon|दूसरा doosra|दूसरी doosri|दूसरे doosre|दे de|"
    "देख dekh|देखने dekhne|देखिए dekhiye|देने dene|दोपहर dopahar|नंबर number|नकली nakli|"
    "नमस्ते namaste|नहीं nahi|नाम naam|ने ne|नॉन non|नॉर्थ North|पक्का pakka|पता pata|"
    "पनीर paneer|पर par|पसंद pasand|पहला pehla|पहले pehle|पहुँच pahunch|पहुँचा pahuncha|"
    "पाया paaya|पास paas|पुराना purana|पूरा poora|प्रकार type|प्रोफ़ाइल profile|"
    "फ़ूड food|फिर phir|बंद band|बचा bacha|बचे bache|बजट budget|बजे baje|बढ़ें badhein|"
    "बता bata|बताइए bataiye|बताए bataye|बदल badal|बदलना badalna|बदलने badalne|बदले badle|"
    "बन ban|बनना banna|बस bas|बहुत bahut|बाकी baaki|बाद baad|बार baar|बारे baare|"
    "बिरयानी biryani|भी bhi|भूल bhool|मँगवाते mangwate|मतलब matlab|मदद madad|"
    "मांसाहारी non-vegetarian|माफ़ maaf|मिठाइयाँ mithaiyan|मिठाई mithai|मिनट minute|"
    "मिला mila|मुक्त free|मुझे mujhe|मूड mood|में mein|मेन्यू menu|मेरी meri|मैंने maine|"
    "यह yeh|यहाँ yahan|या ya|याद yaad|ये ye|रखा rakha|रद्द cancel|रहा raha|रहे rahe|"
    "रहेगा rahega|रहेगी rahegi|रात raat|रास्ते raaste|रेटिंग rating|"
    "रेस्टोरेंट restaurant|लगभग lagbhag|लागू laagu|लिए liye|लिखा likha|लिमिट limit|"
    "लिया liya|लीजिए lijiye|ले le|लेबल label|वह woh|वहाँ wahan|वही wahi|वाला wala|"
    "वाली wali|वाले wale|वालों walon|विकल्प options|वे woh|वेज veg|वैसा waisa|वैसी waisi|"
    "व्यस्त busy|शब्दों shabdon|शर्त shart|शाकाहारी vegetarian|शाम shaam|शुरू shuru|"
    "सकता sakta|सकती sakti|सकते sakte|सब sab|सबसे sabse|सभी sabhi|समझ samajh|सस्ता sasta|"
    "सस्ती sasti|सा sa|साउथ South|साथ saath|सारी saari|सिर्फ़ sirf|सी si|सीफ़ूड seafood|"
    "सुबह subah|सुरक्षित safe|सूची list|से se|सेकंड second|सोच soch|स्ट्रीट street|"
    "स्थिति status|स्वीकार accept|हटा hata|हटाइए hataiye|हटाना hatana|हम hum|"
    "हमेशा hamesha|हाँ haan|हिसाब hisaab|ही hi|हेल्दी healthy|है hai|हैं hain|हो ho|"
    "हों ho|होगी hogi|होता hota|होने hone|रुपये rupaye|"
    "नाश्ते naashte|लंच lunch|डिनर dinner|स्नैक्स snacks|समय samay|उसकी uski|हल्की halki|"
    "ठंडी thandi|ठंड thand|गर्मी garmi|गरम garam|गरमाहट garmahat|बारिश baarish|चाट chaat|"
    "रही rahi|लगती lagti|लगते lagte|अच्छे acche|मौसम mausam|न na|देर der"
)
_LATIN = dict(pair.split(" ") for pair in _PAIRS.split("|"))


def in_latin(text: str) -> str:
    """ "आपको कौन सा चाहिए?" is "Aapko kaun sa chahiye?". Words that aren't ours, such as the name
    of the user, stay as they are."""
    said = re.sub(r"[\u0900-\u0963]+", lambda word: _LATIN.get(word[0], word[0]), text)
    said = said.replace("।", ".")
    return re.sub(r"^\W*[a-z]|(?<=[.!?] )[a-z]", lambda start: start[0].upper(), said)
