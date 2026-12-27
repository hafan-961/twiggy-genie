"""English, Hindi or Hinglish, as the message is, and nothing else: the sentences, and
whole chats with a scripted model."""

import re
from pathlib import Path

import pytest

from app.agent import hindi as rules_in_hindi
from app.agent.hindi import Translator, _line, is_hindi, language_to_use
from app.agent.hinglish import _LATIN, is_foreign, is_ours
from app.agent.wording import (
    choices,
    is_checkout,
    is_greeting,
    is_more,
    is_no,
    is_yes,
    is_yes_to_an_order,
    only_lifts_limits,
    picked_place,
    wants_menu,
)
from tests.test_genie import dish, genie_server, new_chat, tool_calls  # noqa: F401


def hindi(text):
    parts = _line(text)
    assert all(ready for _, ready in parts), parts
    return " ".join(said for said, _ in parts)


# What must not get lost: the amounts, what is over what, and what a yes does.
@pytest.mark.parametrize(
    "english, kept",
    [
        ("Reply yes to place the order.", ["हाँ", "ऑर्डर"]),
        (
            "Please check: Rs 3430 is over Rs 2000 and over your budget of Rs 500. Reply yes again "
            "to place the order for Rs 3430.",
            ["Rs 3430, जो Rs 2000 से ज़्यादा और आपके बजट Rs 500 से ज़्यादा", "Rs 3430 का ऑर्डर", "फिर हाँ"],
        ),
        (
            "With the Dosa from Dosa Hub 7 instead of the Naan, your order would be Rs 629, over "
            "your limit of Rs 300. Swap anyway?",
            ["Naan की जगह Dosa Hub 7 के Dosa", "Rs 629", "आपकी लिमिट Rs 300 से ज़्यादा", "बदल दूँ?"],
        ),
        (
            "From A 1: 1 x X (Large). From B 2: 2 x Y. Total Rs 124, about 39 minutes, to 12, MG "
            "Road. Near Park, Pune.",
            ["A 1 से: 1 x X (Large)", "B 2 से: 2 x Y", "कुल Rs 124, लगभग 39 मिनट", "Road. Near Park"],
        ),
        (
            "There is Rasmalai here, but it isn't safe for you: it has dairy, tree_nut.",
            ["Rasmalai", "सुरक्षित नहीं", "dairy, tree_nut"],
        ),
        ("From now on I'll leave out every dish with dairy or eggs.", ["dairy या eggs", "नहीं"]),
        ("In this chat I'll leave out every dish with soy or eggs.", ["चैट", "soy या eggs", "नहीं"]),
        ("In this chat I'll show you only vegetarian dishes.", ["चैट", "सिर्फ़ शाकाहारी"]),
        ("Okay, dishes with soy or eggs can show up in this chat again.", ["soy या eggs", "फिर से"]),
        ("Okay, it doesn't have to be vegetarian.", ["शाकाहारी", "ज़रूरी नहीं"]),
        ("Your profile says no dairy, so I still leave that out.", ["प्रोफ़ाइल", "dairy नहीं"]),
        ("Okay, it doesn't have to be vegan.", ["वीगन", "ज़रूरी नहीं"]),
        ("I removed Lemon Rice: it has peanut.", ["Lemon Rice", "peanut"]),
        ("Grill Co 43 is closed until 10:30 am. Choose another.", ["Grill Co 43 सुबह 10:30 बजे तक"]),
        (
            "Under Rs 300 and within 30 minutes, here's more spicy biryani, cheapest first:",
            ["Rs 300 के अंदर और 30 मिनट", "तीखी biryani", "सबसे सस्ता पहले"],
        ),
        (
            "You're vegetarian, you like paneer and spicy food and you don't like mushroom.",
            ["शाकाहारी", "paneer और तीखा खाना पसंद है", "mushroom पसंद नहीं है"],
        ),
    ],
)  # fmt: skip
def test_what_code_writes_has_a_rule(english, kept):
    said = hindi(english)
    assert all(part in said for part in kept), said


def test_what_looks_like_a_rule_but_is_not_stays_as_it_is():
    # The blank for a dish must not swallow the next sentence, whatever a name says.
    assert not _line("I removed Dosa. Reply yes to pay Rs 5: it has soy.")[0][1]
    assert not _line("Two would be cheap.")[0][1]


ITALIAN = "Ciao Muhammed, la notte è giovane e i desideri di cibo ancora più!"


@pytest.mark.parametrize(
    "message, earlier, expected",
    [
        ("आज क्या खाने के लिए है?", [], "Hindi"),
        ("yes", ["रसमलाई दिखाओ"], "Hindi"),
        ("2", ["रसमलाई दिखाओ", "ok"], "Hindi"),
        ("Show the menu of Dosa Hub 7", ["रेस्टोरेंट दिखाओ"], "Hindi"),
        ("show me rasmalai", ["रसमलाई दिखाओ"], "English"),
        ("yes", ["रसमलाई दिखाओ", "show me dosa"], "English"),
        ("yes", [], "English"),
        ("mujhe kuch meetha dikhao", [], "Hinglish"),
        ("ek dosa mangwa do", ["रसमलाई दिखाओ"], "Hinglish"),
        ("2", ["mujhe kuch meetha dikhao"], "Hinglish"),
        ("rasmalai", ["mujhe kuch meetha dikhao"], "Hinglish"),
        ("rasmalai", [], "English"),
        ("do you have kheer?", ["menu dikhao"], "English"),
        ("I want it thoda spicy", [], "English"),
        ("show me chow mein", [], "English"),
        # "Hai" is also how people write "hi"
        ("Hai.", [], "English"),
        ("Hai", ["menu dikhao"], "Hinglish"),
        ("Namaskar, केसे हो तुम?", [], "Hindi"),
        # Any other language
        ("Voglio una pizza", ["menu dikhao"], "English"),
        ("எனக்கு தோசை வேண்டும்", ["रसमलाई दिखाओ"], "English"),
    ],
)
def test_the_language_of_a_message(message, earlier, expected):
    assert language_to_use(message, earlier) == expected


@pytest.mark.parametrize(
    "text",
    [
        ITALIAN,
        "Ciao!",
        "Hola amigo, tu barriga me llamó primero!",
        "Bonjour, votre ventre m'a appelé en premier!",
        "Guten Abend, dein Magen hat mich schon gerufen!",
        "Selamat malam, perut anda sudah memanggil saya!",
        "வணக்கம்!",
        "السلام علیکم",
        "Привет!",
        "नमस्कार, तुम्ही कसे आहात?",
        "I'm awake! La luna brilla, il tuo desiderio è un ordine!",
    ],
)
def test_no_other_language_gets_through(text):
    assert not any(is_ours(text, language) for language in ("English", "Hindi", "Hinglish"))


@pytest.mark.parametrize(
    "text, language",
    [
        ("Your stomach called me first!", "English"),
        ("The lamp is hot, and so is the kitchen!", "English"),
        ("Three wishes, all of them food!", "English"),
        ("The Penne Alfredo from Pasta Point 3 has dairy on its label. No nuts.", "English"),
        ("Arre wah, aapke pet ne mujhe sabse pehle bulaya!", "Hinglish"),
        ("अरे वाह, आपके पेट ने मुझे बुलाया!", "Hindi"),
    ],
)  # fmt: skip
def test_ours_get_through_but_only_as_asked(text, language):
    for asked in ("English", "Hindi", "Hinglish"):
        assert is_ours(text, asked) is (asked == language)
    assert not is_foreign(text)


def test_greetings_as_people_type_them():
    for text in ("Hai", "Hai.", "Hii", "Helo", "Namaskar, केसे हो तुम?", "namaste kaise ho aap"):
        assert is_greeting(text), text
    assert not is_greeting("Hai kya dosa?") and not is_greeting("hi, get me a dosa")


def test_every_hindi_word_has_english_letters():
    source = Path(rules_in_hindi.__file__).read_text().split("# --- words inside sentences ---")[1]
    assert not set(re.findall("[\u0900-\u0963]+", source)) - set(_LATIN)


def test_an_emoji_ends_a_sentence():
    said = hindi("नमस्ते, आपका पेट बोला! 😄 The best rated dishes that suit you:")
    assert said == "नमस्ते, आपका पेट बोला! 😄 आपके लिए सबसे अच्छी रेटिंग वाली डिश:"


def test_hinglish_is_the_hindi_in_english_letters():
    parts = _line(
        "Please check: Rs 3430 is over Rs 2000 and over your budget of Rs 500. Reply yes again to "
        "place the order for Rs 3430.",
        "Hinglish",
    )
    said = " ".join(text for text, _ in parts)
    assert (
        all(ready for _, ready in parts)
        and "Rs 3430, jo Rs 2000 se zyada aur aapke budget Rs 500 se zyada hai" in said
    )
    assert said.endswith("Rs 3430 ka order dene ke liye ek baar phir haan kahiye.")


def test_reads_the_short_answers_it_suggests():
    assert is_more("और दिखाओ") and wants_menu("मेन्यू") and wants_menu("मेन्यू दिखाओ")
    assert is_checkout("चेकआउट") and only_lifts_limits("कोई लिमिट नहीं")
    for text in ("हाँ", "हां।", "हाँ, ऑर्डर कर दो", "जी हाँ", "ठीक है ऑर्डर कर दो"):
        assert is_yes(text), text
    assert is_yes_to_an_order("हाँ ऑर्डर कर दो")
    for text in ("ठीक है", "हाँ पर दो कर दो", "हाँ दो", "ऑर्डर मत करो", "नहीं"):
        assert not is_yes(text), text
    assert is_no("नहीं") and is_no("जी नहीं")
    assert choices("पहला वाला कार्ट में डालो", 3) == [0]
    assert choices("दूसरा वाला दे दो", 3) == [1]
    assert picked_place("Dosa Hub 7 का मेन्यू दिखाओ", ["Grill Co 43", "Dosa Hub 7"]) == "Dosa Hub 7"


def test_reads_the_short_answers_in_hinglish_too():
    assert is_more("Aur dikhao") and wants_menu("menu dikhao")
    assert only_lifts_limits("Koi limit nahi")
    assert is_yes("Haan") and is_no("Nahi") and not is_yes("theek hai")
    assert choices("pehla wala cart me daalo", 3) == [0]
    assert picked_place("Dosa Hub 7 ka menu dikhao", ["Grill Co 43", "Dosa Hub 7"]) == "Dosa Hub 7"


async def total_of(chat):
    return (await chat.get("/api/cart"))["total"]


async def test_a_whole_order_in_hindi(new_chat):  # noqa: F811
    chat, d = await new_chat(), dish(max_price=300)
    name = d["name"].split(" (")[0]
    reply, events = await chat.send("डोसा दिखाओ", {"intent": "menu", "dishes": [name]})
    [listed] = [event for event in events if event["type"] == "dishes"]
    assert f"{name} के लिए ये मिला" in listed["heading"] and listed["language"] == "Hindi"
    assert "Which" not in reply and "रुपये" not in reply and "Rs " in reply
    assert "Here's what I found" in str(await _history(chat))  # the chat itself stays in English

    reply, events = await chat.send("पहला वाला कार्ट में डालो")
    assert events[-1]["usage"] == {} and tool_calls(events, "add_to_cart")
    assert "कार्ट में डाल दिया है" in reply and events[-1]["awaiting_confirmation"]
    total = await total_of(chat)
    assert f"कुल Rs {total}, लगभग" in reply and "एलर्जी की जानकारी" in reply
    assert reply.split("\n")[-1] == "ऑर्डर देने के लिए हाँ कहिए।"

    reply, _ = await chat.send("हाँ")
    assert f"हो गया है: Rs {total}" in reply and len(await chat.orders()) == 1


async def _history(chat):
    graph = await chat.app.state.genie._ready()
    state = await graph.aget_state({"configurable": {"thread_id": chat.conversation}})
    return state.values["history"]


async def test_over_2000_needs_the_second_yes_in_hindi_too(new_chat):  # noqa: F811
    chat, d = await new_chat(default_budget=None), dish(min_price=300, max_price=400)
    await chat.order_food(d, quantity=8, message="आठ डोसा ऑर्डर करो")
    total = await total_of(chat)
    assert total > 2000
    reply, events = await chat.send("हाँ")
    assert f"Rs {total}, जो Rs 2000 से ज़्यादा" in reply and "एक बार फिर हाँ" in reply
    assert await chat.orders() == [] and events[-1]["awaiting_confirmation"]
    reply, _ = await chat.send("yes")  # the button on the bill, in a chat that is in Hindi
    assert "हो गया है" in reply and len(await chat.orders()) == 1


async def test_a_whole_order_in_hinglish(new_chat):  # noqa: F811
    chat, d = await new_chat(default_budget=None), dish(min_price=300, max_price=400)
    name = d["name"].split(" (")[0]
    reply, events = await chat.send("mujhe kuch accha dikhao", {"intent": "menu", "dishes": [name]})
    [listed] = [event for event in events if event["type"] == "dishes"]
    assert listed["language"] == "Hinglish" and f"{name} ke liye ye mila" in listed["heading"]
    assert "Aapko" in reply and not is_hindi(reply)
    await chat.send("pehla wala cart me daalo")
    [dish_id] = (await chat.cart()).keys()
    await chat.post("/api/cart/items", json={"dish_id": dish_id, "quantity": 8, "mode": "set"})
    reply, _ = await chat.send("checkout")
    total = await total_of(chat)
    assert total > 2000 and f"Kul Rs {total}, lagbhag" in reply
    assert reply.split("\n")[-1] == "Order dene ke liye haan kahiye."
    reply, _ = await chat.send("haan")
    assert f"Rs {total}, jo Rs 2000 se zyada" in reply and await chat.orders() == []
    reply, _ = await chat.send("haan")
    assert "ho gaya hai" in reply and len(await chat.orders()) == 1


@pytest.mark.parametrize("message", ["Hai.", "hi", "namaste kaise ho", "नमस्ते"])
async def test_a_greeting_in_another_language_is_not_shown(new_chat, message):  # noqa: F811
    chat = await new_chat()
    chat.model.greeting = ITALIAN
    reply, _ = await chat.send(message)
    assert "notte" not in reply and reply


async def test_the_greeting_is_asked_for_in_the_language_of_the_message(new_chat):  # noqa: F811
    chat = await new_chat()
    chat.model.greeting = "Your stomach called me first!"
    reply, _ = await chat.send("Hai.")
    assert "stomach called" in reply
    assert "Write only in English." in chat.model.greeted_with[0].content
    chat = await new_chat()
    chat.model.greeting = "Your stomach called me first!"  # not what was asked for
    reply, _ = await chat.send("नमस्ते")
    assert "stomach" not in reply and is_hindi(reply)
    assert "Write only in Hindi" in chat.model.greeted_with[0].content


async def test_a_reply_in_another_language_is_written_again(new_chat):  # noqa: F811
    chat = await new_chat()
    foreign = chat.model.call("reply", text="Non lo so, ma il cibo è molto buono.")
    good = chat.model.call("reply", text="I don't know that.")
    reply, _ = await chat.send("is it raining?", calls=[foreign, good])
    assert reply.startswith("I don't know that.") or "I don't know that." in reply
    assert any("WRONG_LANGUAGE" in result for result in chat.model.results)
    reply, _ = await chat.send("is it raining now?", calls=[foreign, foreign, good])
    assert "cibo" not in reply and "couldn't work that out" in reply


async def test_words_in_another_language_do_not_undo_an_added_dish(new_chat):  # noqa: F811
    chat, d = await new_chat(), dish(max_price=300)
    say = "Ho aggiunto il piatto, è molto buono!"
    call = chat.model.call("add_to_cart", dish_id=d["id"], quantity=1, say=say)
    request = {"intent": "order", "dishes": [d["name"]]}
    reply, _ = await chat.send(f"order {d['name']}", request, [call])
    assert "piatto" not in reply and "I've added the" in reply and d["id"] in await chat.cart()


async def test_no_in_hindi_places_nothing(new_chat):  # noqa: F811
    chat, d = await new_chat(), dish(max_price=300)
    await chat.order_food(d, message="एक डोसा ऑर्डर करो")
    reply, _ = await chat.send("नहीं")
    assert "कोई ऑर्डर नहीं दिया है" in reply and await chat.orders() == []


async def test_english_gets_english_again(new_chat):  # noqa: F811
    chat, d = await new_chat(), dish(max_price=300)
    await chat.send("डोसा दिखाओ", {"intent": "menu", "dishes": [d["name"]]})
    reply, events = await chat.send("show me the same", {"intent": "menu", "dishes": [d["name"]]})
    assert not is_hindi(reply) and not any("language" in event for event in events)


# --- the words of a model ---


class Speaker:
    name = "speaker"

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    async def act(self, messages, tools):
        from langchain_core.messages import AIMessage

        self.asked.append(messages[-1].content)
        return AIMessage(self.answer), {"model": self.name, "input_tokens": 1, "output_tokens": 1}


async def translated(text, answer, language="Hindi"):
    model = Speaker(answer)
    translator = Translator(model, language)
    assert await translator.turn({"type": "token", "text": text}) == []  # it waits for the end
    events = await translator.turn({"type": "done", "usage": {}})
    return events[0]["text"], model.asked


async def test_a_model_turns_the_rest_with_names_and_prices_hidden():
    text = "I'd take the Butter Chicken at Rs 228. Which one would you like?"
    said, asked = await translated(text, "1| मैं तो <a> लूँ, <b> में।")
    assert said == "मैं तो Butter Chicken लूँ, Rs 228 में। आपको कौन सा चाहिए?"
    assert len(asked) == 1 and "Butter" not in asked[0] and "228" not in asked[0]


@pytest.mark.parametrize(
    "answer",
    [
        "1| मैं तो <a> लूँ।",  # a price is gone
        "1| <a> <b> <b>",
        "1| मैं तो <a> लूँ, <b> में, सिर्फ़ 5 में।",
        "I can't do that",
        "",
    ],
)
async def test_a_wrong_translation_is_not_shown(answer):
    text = "I'd take the Butter Chicken at Rs 228."
    assert (await translated(text, answer))[0] == text


async def test_a_model_never_puts_allergies_into_its_own_words():
    text = "The label lists dairy, but no nuts."
    said, asked = await translated(text, "1| इसमें कुछ नहीं है।")
    assert said == text and asked == []


@pytest.mark.parametrize(
    "english",
    [
        "I've removed the Fruit Custard. It's 3 x Jeera Rice now.",
        "There's no paneer in your cart, only the Masala Dosa and the Jeera Rice.",
        "What would you like to change?",
        "Shall I take everything out of your cart?",
        "Shall I cancel order #12, Rs 340?",
        "The label of the Pani Puri (Regular) lists gluten and dairy, but not eggs.",
        "The label of the Jeera Rice lists no allergens.",
        "Under Rs 300, here's the menu:",
        'There is more on the menu: say "show more", or name a dish, a restaurant or a cuisine: '
        "Chinese, Desserts.",
    ],
)
def test_the_new_sentences_need_no_model(english):
    assert all(ready for _, ready in rules_in_hindi._line(english))
    assert all(ready for _, ready in rules_in_hindi._line(english, "Hinglish"))
