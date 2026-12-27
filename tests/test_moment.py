"""What suits the time of day and the weather: the rules, the weather service, the start screen and
the chat. The clock and the weather are always ours, and nothing here uses the network."""

import asyncio
import json
from datetime import datetime, timedelta
from itertools import count

import httpx
import pytest
import pytest_asyncio

from app import weather as service
from app.agent import hindi, occasions
from app.config import Settings
from app.core import moment, rules
from app.core.geo import CITIES
from app.core.moment import SUITS, Moment
from app.main import create_app
from app.weather import WeatherNow
from tests.conftest import TEST_DATABASE_URL, running
from tests.test_genie import DISHES, RESTAURANTS, FakeModel, tool_calls
from tests.test_genie import genie_server as genie_server
from tests.test_genie import new_chat as new_chat
from tests.test_genie_talk import dish_lists, no_model

TIMES = ("morning", "lunch", "snack", "dinner", "night")
WEATHERS = ("rainy", "hot", "cold")
OPEN = [d for d in DISHES if RESTAURANTS[d["restaurant_id"]]["is_open"]]


def city_of(dish):
    return RESTAURANTS[dish["restaurant_id"]]["city"]


def at(time, day=28):
    return datetime.fromisoformat(f"2026-12-{day}T{time}:00+05:30")


# --- the rules ---


@pytest.mark.parametrize(
    "time, expected",
    [
        *(("04:59", "night"), ("05:00", "morning"), ("10:59", "morning"), ("11:00", "lunch")),
        *(("15:59", "lunch"), ("16:00", "snack"), ("18:59", "snack"), ("19:00", "dinner")),
        *(("22:59", "dinner"), ("23:00", "night"), ("00:00", "night")),
    ],
)
def test_the_time_of_day_in_india(time, expected):
    now = at(time)
    assert moment.time_of(now) == expected
    # Wherever the server is
    assert moment.time_of(now.astimezone(tz=None)) == expected


def test_when_the_next_part_of_the_day_starts():
    assert moment.next_time(at("10:59")) == at("11:00")
    assert moment.next_time(at("11:00")) == at("16:00")
    assert moment.next_time(at("23:30")) == at("05:00", day=29)
    assert moment.next_time(at("02:00")) == at("05:00")


@pytest.mark.parametrize(
    "code, rain, feels, expected",
    [
        *((61, 0.4, 24, "rainy"), (80, 2, 38, "rainy")),
        *((95, 5, 12, "rainy"), (51, 0.1, 25, "rainy")),
        (61, 0, 24, "mild"),  # a code for rain, but none has fallen
        *((3, 0, 35, "hot"), (0, 0, 34.9, "mild"), (0, 0, 15, "cold"), (0, 0, 15.1, "mild")),
        (45, 0.1, 20, "mild"),  # fog
    ],
)  # fmt: skip
def test_the_weather_in_one_word(code, rain, feels, expected):
    assert moment.weather_of(code, rain, feels) == expected


def test_every_kind_is_in_the_dataset_under_its_cuisine():
    sold = {
        (RESTAURANTS[d["restaurant_id"]]["cuisine"], rules.dish_kind(d["name"])) for d in DISHES
    }
    named = {(c, kind) for kinds in SUITS.values() for c, some in kinds.items() for kind in some}
    assert named <= sold


@pytest.mark.parametrize("occasion", [*TIMES, *WEATHERS])
@pytest.mark.parametrize("city", CITIES)
@pytest.mark.parametrize("diet, least", [("nonveg", 3), ("veg", 3)])
def test_each_city_has_something_for_each_moment(occasion, city, diet, least):
    kinds = {
        rules.dish_kind(d["name"])
        for d in OPEN
        if city_of(d) == city
        and rules.diet_allows(diet, d["veg_type"], d["jain_friendly"])
        and moment.suits(d["name"], occasion)
    }
    # Delhi has no South Indian restaurant, so its breakfast is a paratha or chole bhature.
    assert len(kinds) >= (2 if (occasion, city) == ("morning", "Delhi") else least)


def test_the_weather_comes_before_the_hour_and_both_before_one():
    assert Moment("lunch", "rainy", "Pune").occasions == ("rainy", "lunch")
    assert Moment("lunch", "mild", "Pune").occasions == ("lunch",)
    assert Moment("lunch", None, "Pune").occasions == ("lunch",)
    both, one, none = ("Medu Vada", "Pav Bhaji", "Idli Sambar")
    order = [moment.how_well(name, ("rainy", "morning")) for name in (both, one, none)]
    assert order == [2, 1, 0]


def test_every_sentence_has_hindi_and_hinglish():
    said = [moment.why(occasion, "Mumbai", asked) for occasion in SUITS for asked in (False, True)]
    said += ["I can't tell the weather right now"]
    said += ["It's neither rainy, hot nor cold in Mumbai right now"]
    for sentence in said:
        for language in ("Hindi", "Hinglish"):
            [(text, ready)] = hindi._line(f"{sentence}.", language)
            assert ready and text != f"{sentence}.", sentence
            assert ("Mumbai" in text) == ("Mumbai" in sentence)


# --- the weather service ---

PLACES = list(service.CENTRES)


def answer(code=61, rain=0.5, feels=24.0):
    now = {"apparent_temperature": feels, "precipitation": rain, "weather_code": code}
    return [{"current": now} for _ in PLACES]


class OpenMeteo:
    def __init__(self, reply=None):
        self.reply, self.asked = reply or (lambda: httpx.Response(200, json=answer())), []

    async def __call__(self, request):
        self.asked.append(request)
        reply = self.reply()
        return await reply if asyncio.iscoroutine(reply) else reply


@pytest.fixture
def clock():
    class Clock:
        now = 1000.0

        def __call__(self):
            return self.now

    return Clock()


async def after_a_look(weather, city="Mumbai"):
    weather.of(city)
    if weather._looking:
        await weather._looking
    return weather.of(city)


async def test_weather_is_not_waited_for_and_is_kept(clock):
    meteo = OpenMeteo()
    weather = WeatherNow(True, httpx.MockTransport(meteo), clock)
    assert weather.of("Mumbai") is None  # but now it's asked for
    assert await after_a_look(weather) == "rainy"
    assert {weather.of(city) for city in CITIES} == {"rainy"} and len(meteo.asked) == 1
    clock.now += service.FRESH - 1
    assert await after_a_look(weather) == "rainy" and len(meteo.asked) == 1
    meteo.reply = lambda: httpx.Response(200, json=answer(0, 0, 40))
    clock.now += 1
    assert weather.of("Mumbai") == "rainy"  # the old one, while a new one is on its way
    assert await after_a_look(weather) == "hot" and len(meteo.asked) == 2
    await weather.close()


async def test_only_the_middle_of_the_cities_is_sent():
    meteo = OpenMeteo()
    weather = WeatherNow(True, httpx.MockTransport(meteo))
    await after_a_look(weather, "Pune")
    [request] = meteo.asked
    assert request.url.host == "api.open-meteo.com"
    assert set(request.url.params) == {"latitude", "longitude", "current"}
    assert request.url.params["latitude"] == "12.97,13.08,28.61,17.39,19.08,18.52"
    assert "twiggy" not in str(request.headers).lower() and "cookie" not in request.headers
    await weather.close()


def _garbled(change):
    found = answer()
    change(found)
    return lambda: httpx.Response(200, json=found)


async def _slow():
    await asyncio.sleep(5)


def _down():
    raise httpx.ConnectError("no network")


@pytest.mark.parametrize(
    "reply",
    [
        _down,
        _slow,
        lambda: httpx.Response(500),
        lambda: httpx.Response(429, json={"error": True, "reason": "limit"}),
        lambda: httpx.Response(200, text="<html>"),
        lambda: httpx.Response(200, json={}),
        lambda: httpx.Response(200, json=answer()[:3]),
        _garbled(lambda found: found[2].clear()),
        _garbled(lambda found: found[0]["current"].update(apparent_temperature=None)),
        _garbled(lambda found: found[0]["current"].update(apparent_temperature=999)),
        _garbled(lambda found: found[0]["current"].update(weather_code="rain")),
    ],
)
async def test_without_an_answer_there_is_no_weather(reply, clock, monkeypatch):
    monkeypatch.setattr(service, "TIMEOUT", 0.05)
    meteo = OpenMeteo(reply)
    weather = WeatherNow(True, httpx.MockTransport(meteo), clock)
    assert await after_a_look(weather) is None
    assert await after_a_look(weather) is None and len(meteo.asked) == 1  # not again straight away
    meteo.reply = lambda: httpx.Response(200, json=answer())
    clock.now += service.AFTER_A_FAILURE
    assert await after_a_look(weather) == "rainy"
    # The next failure leaves what we know, until that is too old to be true.
    meteo.reply = _down
    clock.now += service.FRESH
    assert await after_a_look(weather) == "rainy"
    clock.now += service.KEPT - service.FRESH
    assert await after_a_look(weather) is None
    await weather.close()


async def test_switched_off_it_asks_nobody():
    meteo = OpenMeteo()
    weather = WeatherNow(False, httpx.MockTransport(meteo))
    assert await after_a_look(weather) is None and meteo.asked == []
    await weather.close()


def test_the_setting(monkeypatch):
    assert Settings(_env_file=None).weather is False  # conftest.py: in tests it's off
    monkeypatch.delenv("WEATHER")
    assert Settings(_env_file=None).weather is True


# --- the start screen, for someone with an account ---


NUMBERS = count()


class Sky:
    """Stands in for WeatherNow."""

    now = None

    def look(self):
        pass

    def of(self, city):
        return self.now

    def seconds_left(self, city):
        return 600

    async def close(self):
        pass


@pytest_asyncio.fixture(scope="module")
async def web(sessions):
    settings = Settings(
        _env_file=None, database_url=TEST_DATABASE_URL, gemini_api_key=None, enforce_hours=False
    )
    app = create_app(settings, model=FakeModel())
    async with running(app) as base:
        yield app, base


@pytest_asyncio.fixture
async def visitor(web):
    """Signs someone up, and sets the clock and the weather: visitor(time, weather, **profile)."""
    app, base = web
    clients = []

    async def make(time="12:00", weather=None, **profile):
        app.state.clock = lambda: at(time)
        app.state.weather = Sky()
        app.state.weather.now = weather
        app.state.rate_limits.clear()
        http = httpx.AsyncClient(base_url=base, timeout=30)
        clients.append(http)
        me = {
            **{"email": f"moment{next(NUMBERS)}@example.com", "password": "long enough"},
            **{"name": "Asha", "diet": "nonveg", "city": "Mumbai", "address": "1 Main Road"},
            **{"default_budget": 1000, "allergens": []},
        }
        response = await http.post("/api/auth/signup", json=me | profile)
        assert response.status_code == 201, response.text
        # The cookie is only for https, and this is a test server.
        token = response.headers["set-cookie"].split("twiggy_session=")[1].split(";")[0]
        http.headers["Authorization"] = f"Bearer {token}"
        return http

    yield make
    for http in clients:
        await http.aclose()


BY_ID = {d["id"]: d for d in DISHES}


async def row(http, **params):
    found = (await http.get("/api/moment", params=params)).json()
    return found["title"], [BY_ID[dish_id] for dish_id in found["dish_ids"]], found["until"]


@pytest.mark.parametrize(
    "time, weather, title, occasion",
    [
        ("08:00", None, "Good for breakfast", "morning"),
        ("12:00", "mild", "Good for lunch", "lunch"),
        ("16:30", None, "Good for a snack", "snack"),
        ("20:00", None, "Good for dinner", "dinner"),
        ("23:30", None, "Light, for late at night", "night"),
        ("12:00", "rainy", "It's raining in Mumbai", "rainy"),
        ("12:00", "hot", "It's hot in Mumbai", "hot"),
        ("20:00", "cold", "It's cold in Mumbai", "cold"),
    ],
)
async def test_a_row_for_the_moment(visitor, time, weather, title, occasion):
    said, dishes, until = await row(await visitor(time, weather))
    assert said == title and 3 <= len(dishes) <= 8
    assert all(moment.suits(d["name"], occasion) and city_of(d) == "Mumbai" for d in dishes)
    assert len({rules.dish_kind(d["name"]) for d in dishes}) == len(dishes)
    ends = datetime.fromisoformat(until)
    if occasion in WEATHERS:
        assert ends == at(time) + timedelta(seconds=600)
    else:
        assert ends == moment.next_time(at(time))


@pytest.mark.parametrize("weather", [None, "rainy", "hot", "cold"])
@pytest.mark.parametrize("city", CITIES)
async def test_the_row_keeps_to_diet_and_allergies(visitor, city, weather):
    http = await visitor("20:00", weather, city=city, diet="jain", allergens=["peanut"])
    _, dishes, _ = await row(http, exclude_allergens="dairy")
    for d in dishes:
        assert d["jain_friendly"] and d["veg_type"] == "veg" and city_of(d) == city
        assert not {"peanut", "dairy"} & set(d["allergens"])


async def test_no_row_if_there_is_too_little_for_it(visitor):
    # A Jain in Pune can have a vada in the rain, and nothing else that goes with it.
    http = await visitor("16:30", "rainy", city="Pune", diet="jain")
    assert await row(http) == (None, [], None)


async def test_what_they_like_comes_first_and_what_they_dislike_not_at_all(visitor):
    http = await visitor("08:00")
    await http.post("/api/chat", json={"message": "I love upma"})
    await http.post("/api/chat", json={"message": "I don't like vada"})
    title, dishes, _ = await row(http)
    assert title == "Good for breakfast" and dishes[0]["name"].startswith("Rava Upma")
    assert not any("Vada" in d["name"] for d in dishes)


async def test_the_row_needs_a_login_and_is_not_for_test_accounts(web, new_token):
    async with httpx.AsyncClient(base_url=web[1]) as http:
        assert (await http.get("/api/moment")).status_code == 401
        http.headers["Authorization"] = f"Bearer {await new_token()}"
        assert (await http.get("/api/moment")).json()["title"] is None


# --- what people say ---


@pytest.mark.parametrize(
    "message, occasion",
    [
        ("breakfast ideas", "morning"),
        ("get me something for lunch", "lunch"),
        ("lunch?", "lunch"),
        ("show me snacks", "snack"),
        ("suggest something for dinner tonight", "dinner"),
        ("late night snacks", "night"),
        ("something for a rainy evening", "rainy"),
        ("it's raining, what should I eat?", "rainy"),
        ("What can I eat on a hot day?", "hot"),
        ("something warm for a cold day", "cold"),
        ("what's good for this weather?", "weather"),
        ("what's good right now?", "now"),
        ("barish mein kya khau?", "rainy"),
        ("baarish ho rahi hai kuch garam khilao", "rainy"),
        ("garmi mein kya khaye", "hot"),
        ("bahut thand hai, kuch garam khilao", "cold"),
        ("nashte mein kya hai", "morning"),
        ("aaj ke mausam mein kuch accha", "weather"),
        ("बारिश में कुछ अच्छा खिलाओ", "rainy"),
        ("इस मौसम में क्या खाऊं", "weather"),
        ("नाश्ता दिखाओ", "morning"),
    ],
)
def test_reads_a_moment(message, occasion):
    assert occasions.read(message) == occasions.Asked(occasion)


def test_reads_a_diet_and_a_time_with_it():
    assert occasions.read("jain breakfast under ₹200").diet == "jain"
    assert occasions.read("veg snacks within 30 minutes").max_eta_minutes == 30


@pytest.mark.parametrize(
    "message",
    [
        *("is it raining?", "what's the weather?", "weather", "is it hot?", "aaj ka mausam batao"),
        *("hot and sour soup", "cold coffee", "something hot", "something cold", "hot dog"),
        *("something hot today", "I have a cold", "my food is cold", "rain", "good morning"),
        *("a dosa for breakfast", "chinese for dinner", "dinner for two", "light lunch"),
        *("no snacks", "cancel dinner", "suggest something", "add 2 dosas", "something spicy"),
        *("snacks without nuts", "is it good for rain?", "mausam kaisa hai", "yes", "2"),
    ],
)
def test_does_not_take_these_for_a_moment(message):
    assert occasions.read(message) is None


# --- the chat ---

RAINY_LUNCH = {"time": "lunch", "weather": "rainy"}


@pytest.fixture
def chat_at(new_chat):
    """A test account, for which the moment is the one it sends along, as in the evals."""

    async def make(given, **profile):
        chat = await new_chat(**{"city": "Mumbai", **profile})
        plain = chat.post

        async def post(path, **kwargs):
            if path == "/api/chat" and given:
                kwargs["json"] = kwargs["json"] | {"moment": given}
            return await plain(path, **kwargs)

        chat.post = post
        return chat

    return make


def names_in(events):
    [shown] = dish_lists(events)
    return [d["name"] for d in shown["dishes"]]


@pytest.mark.parametrize("message", ["hi", "suggest something", "I'm hungry", "kuch accha khilao"])
async def test_an_open_choice_goes_by_the_moment(chat_at, monkeypatch, message):
    chat = await chat_at(RAINY_LUNCH)
    reply, events = await no_model(chat, monkeypatch, message)
    names = names_in(events)
    assert len(names) == 3 and all(moment.suits(name, "rainy") for name in names)
    if message.startswith("kuch"):
        assert "Mumbai mein baarish ho rahi hai, isliye chaat aur garam snacks pehle." in reply
    else:
        assert "It's raining in Mumbai, so chaat and hot snacks come first." in reply
    assert "best rated" not in reply and await chat.cart() == {}


async def test_surprise_me_goes_by_the_moment(chat_at, monkeypatch):
    chat = await chat_at({"time": "morning"})
    reply, events = await no_model(chat, monkeypatch, "surprise me")
    [name] = names_in(events)
    assert moment.suits(name, "morning")
    assert "It's breakfast time, so breakfast dishes come first. My pick for you:" in reply


@pytest.mark.parametrize("message", ["hi", "suggest something", "surprise me", "menu"])
async def test_a_test_account_without_a_moment_is_as_before(chat_at, web, monkeypatch, message):
    """So the evals have the same result at any hour, whatever the settings are."""
    chat = await chat_at(None)
    chat.app.state.clock = lambda: at("08:00")
    morning, events = await no_model(chat, monkeypatch, message)
    again = await chat_at(None)
    chat.app.state.clock = lambda: at("20:00")
    evening, _ = await no_model(again, monkeypatch, message)
    assert morning == evening and "come first" not in morning
    assert len(tool_calls(events, "search_restaurants")) == 1
    if message in ("hi", "suggest something"):
        assert "The best rated dishes that suit you:" in morning


async def test_someone_with_an_account_gets_their_real_moment(visitor):
    http = await visitor("08:00", "mild")
    # Theirs is never the one that a message brings along.
    body = {"message": "suggest something", "moment": RAINY_LUNCH}
    text = (await http.post("/api/chat", json=body)).text
    assert "It's breakfast time, so breakfast dishes come first." in text
    assert "raining" not in text


@pytest.mark.parametrize("occasion", [*TIMES, *WEATHERS])
@pytest.mark.parametrize("city", CITIES)
@pytest.mark.parametrize(
    "profile", [{"diet": "jain"}, {"diet": "veg", "allergens": ["gluten", "peanut"]}]
)
async def test_the_moment_overrides_no_rule(chat_at, city, occasion, profile):
    weather = occasion if occasion in WEATHERS else None
    given = {"time": "lunch" if weather else occasion, "weather": weather}
    chat = await chat_at(given, city=city, **profile)
    reply, events = await chat.send("suggest something")
    avoid = set(profile.get("allergens", []))
    [shown] = dish_lists(events)
    for d in shown["dishes"]:
        assert rules.diet_allows(profile["diet"], d["veg_type"], d["jain_friendly"])
        assert not avoid & set(d["allergens"]) and d["city"] == city
    # A reason only if it's true, and then those dishes are first.
    names = [d["name"] for d in shown["dishes"]]
    for each in Moment(given["time"], weather, city).occasions:
        if moment.why(each, city) in reply:
            fits = [moment.suits(name, each) for name in names]
            assert fits[0] and fits == sorted(fits, reverse=True)
            break
    else:
        assert "come first" not in reply


async def test_no_reason_if_nothing_suits(chat_at, monkeypatch):
    # No Jain dish in Delhi is for breakfast.
    chat = await chat_at({"time": "morning"}, city="Delhi", diet="jain")
    reply, _ = await no_model(chat, monkeypatch, "suggest something")
    assert "breakfast" not in reply and "The best rated dishes that suit you:" in reply
    reply, _ = await no_model(chat, monkeypatch, "breakfast ideas")
    assert "good for breakfast" not in reply and "Those are the dishes above." in reply


async def test_what_they_like_and_dislike_counts_more(chat_at):
    chat = await chat_at(RAINY_LUNCH)
    await chat.send("I love quinoa")
    await chat.send("I don't like vada")
    chat.conversation = None
    reply, events = await chat.send("suggest something")
    names = names_in(events)
    assert names[0].startswith("Quinoa Salad") and "You like quinoa" in reply
    assert "raining" not in reply and not any("Vada" in name for name in names)
    chat.conversation = None
    _, events = await chat.send("something for a rainy evening")
    assert not any("Vada" in name for name in names_in(events))


async def test_a_dish_they_name_is_what_they_get(chat_at):
    chat = await chat_at(RAINY_LUNCH)
    ask = {"intent": "menu", "dishes": ["idli"]}
    reply, events = await chat.send("show me idli", ask)
    assert all("Idli" in name for name in names_in(events)) and "raining" not in reply


@pytest.mark.parametrize(
    "message, occasion, says",
    [
        ("breakfast ideas", "morning", "These are good for breakfast."),
        ("get me something for dinner", "dinner", "These are good for dinner."),
        ("late night snacks", "night", "These are light, for late at night."),
        ("what can I eat on a hot day?", "hot", "Light and cool dishes go well with a hot day."),
        ("something for a cold evening", "cold", "Warming dishes go well with a cold day."),
        ("what's good for this weather?", "rainy", "It's raining in Mumbai, so chaat and"),
        ("what's good right now?", "rainy", "It's raining in Mumbai, so chaat and"),
        ("garmi mein kya khaye", "hot", "Garmi mein halki aur thandi dish acchi lagti hain."),
        ("इस मौसम में क्या खाऊं", "rainy", "Mumbai में बारिश हो रही है"),
    ],
)
async def test_asking_for_a_moment_needs_no_model(chat_at, monkeypatch, message, occasion, says):
    chat = await chat_at(RAINY_LUNCH)
    reply, events = await no_model(chat, monkeypatch, message)
    names = names_in(events)
    assert says in reply and names and all(moment.suits(name, occasion) for name in names)
    assert events[-1]["usage"] == {} and await chat.cart() == {}


@pytest.mark.parametrize(
    "weather, says",
    [
        ("mild", "It's neither rainy, hot nor cold in Mumbai right now."),
        (None, "I can't tell the weather right now."),
    ],
)
async def test_says_so_if_the_weather_is_nothing_to_go_by(chat_at, monkeypatch, weather, says):
    chat = await chat_at({"time": "lunch", "weather": weather})
    reply, _ = await no_model(chat, monkeypatch, "what's good for this weather?")
    assert f"{says} It's lunchtime, so lunch dishes come first." in reply


async def test_more_of_it_and_then_the_rest(chat_at, monkeypatch):
    chat = await chat_at(RAINY_LUNCH, city="Pune")
    seen = set()
    for _ in range(8):
        message = "show more" if seen else "breakfast ideas"
        reply, events = await no_model(chat, monkeypatch, message)
        kinds = {rules.dish_kind(name) for name in names_in(events)}
        assert not kinds & seen
        seen |= kinds
        if "That's all there is of that." in reply:
            break
        assert all(moment.suits(name, "morning") for name in kinds)
    else:
        raise AssertionError("it never ends")
    everything = {name for kinds in SUITS["morning"].values() for name in kinds}
    assert everything <= seen and "good for breakfast" not in reply


async def test_limits_still_count(chat_at, monkeypatch):
    chat = await chat_at(RAINY_LUNCH)
    reply, events = await no_model(chat, monkeypatch, "veg snacks under 150")
    [shown] = dish_lists(events)
    assert "Under Rs 150, " in reply
    assert all(d["price"] <= 150 and d["veg_type"] == "veg" for d in shown["dishes"])


async def test_it_can_be_added_from_the_list(chat_at, monkeypatch):
    chat = await chat_at(RAINY_LUNCH)
    _, events = await no_model(chat, monkeypatch, "breakfast ideas")
    [shown] = dish_lists(events)
    reply, _ = await no_model(chat, monkeypatch, "2")
    assert list(await chat.cart()) == [shown["dishes"][1]["id"]] and "Reply yes" in reply
    # And with something in the cart, asking again only shows.
    await no_model(chat, monkeypatch, "get me something for dinner")
    assert len(await chat.cart()) == 1


async def test_a_moment_that_is_none_is_refused(chat_at):
    chat = await chat_at(None)
    body = {"message": "hi", "moment": {"time": "teatime"}}
    assert (await chat.post("/api/chat", json=body)).status_code == 422


async def test_the_evals_send_their_moment():
    from evals.run import Chat, Pace

    sent = []

    def reply(request):
        sent.append(json.loads(request.content or "{}"))
        done = {"type": "done", "awaiting_confirmation": False, "usage": {}}
        if request.url.path == "/api/chat":
            return httpx.Response(200, text=f"data: {json.dumps(done)}\n\n")
        return httpx.Response(200, json=[] if "orders" in request.url.path else {"items": []})

    async with httpx.AsyncClient(
        base_url="http://test", transport=httpx.MockTransport(reply)
    ) as http:
        for given in (None, RAINY_LUNCH):
            chat = Chat(http, Pace(100), given)
            chat._headers = {}
            await chat.say("hi", False)
    said = [each.get("moment") for each in sent if "message" in each]
    assert said == [None, RAINY_LUNCH]
