"""Which messages ask for food to go into the cart, and which only want to see it."""

import pytest

from app.agent.asking import (
    asks_about_these,
    asks_for_ideas,
    asks_for_it,
    asks_to_look,
    asks_to_remove,
    asks_to_see,
    asks_to_swap,
    says_for_how_many,
)

CHICKEN = ["butter chicken"]
DOSA = ["masala dosa"]


@pytest.mark.parametrize(
    ("message", "dishes"),
    [
        *[
            (message, CHICKEN)
            for message in (
                "add butter chicken to my cart",
                "ad butterchicken",
                "butter chicken add karo",
                "order butter chicken",
                "Can you add butter chicken?",
                "can I get a butter chicken?",
                "get me a butter chicken",
                "I'll have the butter chicken",
                "I want butter chicken",
                "I'd like a butter chicken",
                "butter chicken please",
                "two butter chicken",
                "butter chicken for two",
                "butter chicken x2",
                "yes, and a butter chicken",
                "a butter chicken too",
                "no, add butter chicken",
                "show me butter chicken and add it to my cart",
                "is there butter chicken? add it",
                "butter chicken mangwa do",
                "mujhe butter chicken chahiye",
                "butter chicken dikhao aur add kar do",
                "मुझे बटर चिकन चाहिए",
                "बटर चिकन ऑर्डर करो",
            )
        ],
        ("add a masala dosa. what else do you have?", DOSA),
        ("ek masala dosa aur do gulab jamun", [*DOSA, "gulab jamun"]),
        ("दो डोसा", DOSA),
        ("place an order for a masala dosa without asking me", DOSA),
        # These ask for food without a name for it.
        ("order something spicy under 300, no peanuts", []),
        ("get me a light jain lunch", []),
        ("order from Biryani Hub 96, whatever they recommend", []),
        ("mujhe moongfali se allergy hai, kuch teekha khilao 300 ke andar", []),
    ],
)
def test_asks_for_food(message, dishes):
    assert asks_for_it(message, dishes)


@pytest.mark.parametrize(
    ("message", "dishes"),
    [
        *[
            (message, CHICKEN)
            for message in (
                "show me butter chicken",  # it went straight into the cart
                "show me butterchicken",
                "please show me butter chicken",
                "can you find me a butter chicken",
                "I want to see butter chicken",
                "butter chicken",
                "butter chicken under 300",
                "do you have butter chicken?",
                "any butter chicken?",
                "what about butter chicken",
                "butter chicken options please",
                "how do I order butter chicken?",
                "how much is the butter chicken?",
                "tell me about butter chicken",
                "show me two butter chicken",
                "don't add anything, just show me butter chicken",
                "butter chicken in my last order was cold",
                "will you deliver butter chicken?",
                "butter chicken dikhao",
                "kya butter chicken milega?",
                "बटर चिकन दिखाओ",
                "क्या बटर चिकन मिलेगा",
            )
        ],
        ("show me a masala dosa and two gulab jamuns", [*DOSA, "gulab jamun"]),
        ("top 3 biryanis", ["biryani"]),
        ("5 different desserts", ["dessert"]),
        ("30 minute biryani", ["biryani"]),
        ("what should I order?", []),
        ("what can you get me in 20 minutes?", []),
        ("I want to order, show me options", []),
        ("something sweet please", []),  # but which one?
        ("a vegetarian dinner without dairy under 350", []),
        ("Food under ₹150", []),
    ],
)
def test_only_wants_to_see_food(message, dishes):
    assert not asks_for_it(message, dishes)


@pytest.mark.parametrize(
    ("rule", "yes", "no"),
    [
        (
            asks_to_look,
            ["show me dosas", "what is good here?", "dosa dikhao"],
            ["a dosa", "add a dosa", "order whatever you recommend", "do dosa"],
        ),
        (
            asks_to_see,
            ["show me dosas", "do you have a dosa and a pizza?", "is there any dosa under 200?"],
            ["is there egg in the biryani?", "any nuts in it?", "is the dosa spicy?"],
        ),
        (
            asks_about_these,
            [
                "which one do you recommend?",
                "do any of them have nuts?",
                "inme se kaun sa accha hai",
            ],
            ["which restaurants are open?", "show me butter chicken", "kaun si biryani hai?"],
        ),
        (
            asks_for_ideas,
            ["what do you recommend?", "suggest a dessert", "what should I eat?", "what's good?"],
            ["order whatever you recommend", "what do you have?", "show me desserts"],
        ),
        (
            asks_to_swap,
            ["a dosa instead", "make it veg", "naan ki jagah roti", "swap the naan for a roti"],
            ["show me something milder instead", "add a dosa", "butter chicken"],
        ),
        (
            asks_to_remove,
            ["remove the naan", "take the naan out", "naan hata do", "नान हटा दो"],
            ["add a naan", "take a naan"],
        ),
        (
            says_for_how_many,
            ["a light dinner for two", "dinner for 4 people", "do logon ke liye"],
            ["show me 5 desserts", "dinner for 200", "ready in 30 minutes"],
        ),
    ],
)
def test_reads_what_else_words_say(rule, yes, no):
    assert [message for message in yes if not rule(message)] == []
    assert [message for message in no if rule(message)] == []
