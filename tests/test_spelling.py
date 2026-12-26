import json
import time

import pytest

from app.agent.spelling import put_right
from tests.test_genie import DISHES, RESTAURANTS


@pytest.mark.parametrize(
    "typed, meant",
    [
        # What a user typed, letter by letter
        ("i need somelunch", "i need some lunch"),
        ("recommand me somethign whihc fits me", "recommend me something which fits me"),
        ("abything else", "anything else"),
        ("rivew anyway", "review anyway"),
        ("list me all restaurents", "list me all restaurants"),
        ("list me resuaturents", "list me restaurants"),
        ("menue", "menu"),
    ],
)
def test_puts_everyday_words_right(typed, meant):
    assert put_right(typed) == meant


@pytest.mark.parametrize(
    "message",
    [
        "chicken breast with a candle",
        "forget the last one",
        "the best one at last",
        "mujhe kuch accha khila do",
        "bhook lagi hai yaar",
        "मेन्यू दिखाओ",
        "",
    ],
)
def test_leaves_other_words_alone(message):
    assert put_right(message) == message


def test_leaves_the_names_of_dishes_and_restaurants_alone():
    names = [*(d["name"] for d in DISHES), *(r["name"] for r in RESTAURANTS.values())]
    changed = {name: put_right(name) for name in names if put_right(name) != name}
    assert changed == {}, json.dumps(changed)


def test_a_long_message_of_nonsense_takes_no_time():
    started = time.perf_counter()
    put_right(" ".join(f"qzx{'abcdefgh'[i % 8]}w{'rstuv'[i % 5]}ey" for i in range(100)))
    assert time.perf_counter() - started < 0.5
