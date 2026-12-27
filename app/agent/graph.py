"""One chat turn as a LangGraph graph (docs/plan.md, section 7).

The model reads the message and picks dishes. Code decides whether to show, ask or act,
what counts as "yes", and when place_order is called.

    begin ─► route ─┬─► ask / menu / confirm / manage / quantity / add
                    └─► look ─► agent ⇄ tools
                                  └─► checkout (preview, then wait for yes) ─► finish

Nothing goes into the cart unless they asked for it (asking.py). A message that only names food
gets a list to choose from, by `menu`.

Model calls are slow, so a normal order takes two: one to read the message and one to pick a
dish. Code searches in between, and the model's reply comes along with its choice. If nothing
fits, code says why and offers dishes that do, so that takes only the first.
"""

import asyncio
import difflib
import json
import logging
import random
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import chain, zip_longest
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.agent import claims, labels, occasions, places, plainly, prompts, remembering, shown
from app.agent.asking import (
    asks_for_ideas,
    asks_for_it,
    asks_to_look,
    asks_to_remove,
    asks_to_see,
    asks_to_swap,
    says_for_how_many,
)
from app.agent.counting import Count, changes, closest, of_the_one, only_count
from app.agent.fallback import AllModelsBusy
from app.agent.hindi import language_to_use
from app.agent.hinglish import is_ours
from app.agent.llm import Model, Request, Usage
from app.agent.spelling import put_right
from app.agent.tools import MODEL_TOOLS, REPLY, McpTools, ToolResult, as_text
from app.agent.wording import (
    asks_for_everything,
    asks_for_restaurants,
    asks_for_something_else,
    asks_for_theirs,
    asks_to_cancel,
    asks_to_empty,
    asks_total,
    asks_whether_to,
    asks_which_is,
    claims_a_change,
    goes_ahead,
    goes_on,
    is_a_name,
    is_checkout,
    is_done_choosing,
    is_greeting,
    is_more,
    is_no,
    is_question,
    is_vague,
    is_yes,
    is_yes_to_an_order,
    leaves_it_to_us,
    leaves_open,
    mentions,
    names_a_dish,
    numbers_said,
    only_lifts_limits,
    orders_the_rest,
    picked_place,
    says_anyway,
    says_instead,
    sets_a_diet,
    sorted_by,
    takes_it,
    turns_down,
    wants_best,
    wants_change,
    wants_menu,
    wants_one,
    wants_others,
    wants_restaurant_list,
    without_what,
)
from app.core import allowing, memory, moment, rules
from app.core.allergens import allergen_names
from app.core.memory import Fact, Memories, Told
from app.core.moment import Moment, Occasion
from app.core.schemas import MAX_RUPEES

logger = logging.getLogger(__name__)

MAX_ROUNDS = 5
GREETING_SECONDS = 5  # then a fixed greeting will do
MOST_SEARCHES = 4  # at once, for a message that names several dishes
HISTORY_KEPT = 16
MOST_SUGGESTED = 3  # when nothing fits
MOST_LISTED = 8  # when they ask for a menu
MOST_PLACES = 30  # when they ask for restaurants: all of them, a city has 20
MOST_LOOKED_FOR = 3  # searches for dishes that suit the moment, if the first has too few
MOST_REMEMBERED = 200  # dishes shown in this chat
SPICE_FILTERS = {"spicy": {"min_spice": rules.SPICY}, "mild": {"max_spice": rules.MILD}}
# What a list begins with, by what it's sorted by
FIRST = {"price": "cheapest", "eta_minutes": "fastest", "rating": "best rated"}
# What the web app shows of a listed dish
ON_A_CARD = (
    *("id", "name", "price", "veg_type", "spice_level", "eta_minutes"),
    *("restaurant_id", "restaurant_name", "cuisine", "city", "distance_km"),
    *("jain_friendly", "allergens", "rating", "prep_minutes", "closes_at"),
)


class State(TypedDict, total=False):
    # Kept for the whole conversation
    history: list[dict]  # {"role": "user" or "assistant", "text"}
    shown: list[list[str]]  # what this chat has listed: [kind of dish, restaurant id]
    allergens: list[str]  # stated in chat. Only plain words take one out: see _allow_again
    # max_total, max_eta_minutes, diet. None: taken back. After an order, only the diet stays.
    limits: dict
    agreed_total: int  # over their limit or budget, but they said yes to this much
    # Set by one turn, answered by the next, and only the next
    offered: dict  # last turn's seven below, moved aside while this turn runs
    pending: dict | None  # a previewed order waiting for yes
    pending_limit: bool  # their order is over their limit: "go on anyway?"
    pending_diet: dict | None  # a request against the diet asked for earlier: "after all?"
    pending_more: bool | None  # "something else?", about the cart. See _greet
    offer: dict | None  # dishes to choose from, or the one being added. See shown.py
    places: list[str] | None  # restaurants to choose from, by name
    pending_count: dict | None  # "one more", but of which dish in the cart?
    pending_sure: dict | None  # "shall I cancel order #7?", as nobody plainly said so
    asked: bool  # we just asked a clarifying question
    did_you_mean: bool  # that question was about the name of a restaurant
    learned: list[list[str]]  # what we remembered last turn, for "forget that": [kind, value]
    # This turn
    message: str
    hello: str  # how the model greets them back, if they only said hello
    heard: str  # the message with its typos put right, for the checks that go by words
    request: dict
    cart: dict
    start: dict  # the cart as it was before the model could change it
    counts: dict  # dish id -> how many of it they plainly asked for. See counting.py
    changed: bool  # the cart was edited, so preview it
    scratch: list[BaseMessage]  # the model's tool calls and their results
    rounds: int
    reply: list[str]
    next: str
    seen: dict  # dish id -> the dish as the cart has it, for dishes shown to the model
    wanted: dict  # dish they named -> ids of the ones we found. See _forgotten
    usage: dict  # model name -> calls, input_tokens, output_tokens


@dataclass
class Turn:
    """What one turn needs but must not be saved with the conversation."""

    model: Model
    tools: McpTools
    specs: list[dict]  # the tools, as described to the model
    emit: Callable[[dict], None]
    memories: Memories  # what the user told us in this chat and earlier ones
    name: str = ""  # what to call the user, if we know
    moment: Moment | None = None  # the time of day and the weather. None: they don't count


Run = Runtime[Turn]


def _say(state: State, runtime: Run, text: str) -> list[str]:
    """Send text to the user. Returns the reply so far."""
    reply = state.get("reply", [])
    runtime.context.emit({"type": "token", "text": ("\n\n" if reply else "") + text})
    return [*reply, text]


def _to(runtime: Run, words: str) -> str:
    """ "Happy to help" or "Happy to help, Asha". Code says the name, the model isn't asked to."""
    return f"{words}, {runtime.context.name}" if runtime.context.name else words


def add_usage(total: dict, used: Usage) -> dict:
    """Count one more call. Per model, because a fallback may have a different price."""
    one_call = {"calls": 1, **{key: value for key, value in used.items() if key != "model"}}
    before = total.get(used["model"], {})
    return {
        **total,
        used["model"]: {key: before.get(key, 0) + value for key, value in one_call.items()},
    }


def _past(state: State) -> list[BaseMessage]:
    kinds = {"user": HumanMessage, "assistant": AIMessage}
    return [kinds[m["role"]](m["text"]) for m in state.get("history", [])]


def _listed(items: list[dict]) -> str:
    return ", ".join(f"{i['quantity']} x {i['name']}" for i in items)


def _by_place(items: list[dict]) -> dict[str, list[dict]]:
    """The dishes of each restaurant, under its name."""
    places: dict[str, list[dict]] = {}
    for item in items:
        places.setdefault(item["restaurant_name"], []).append(item)
    return places


def _with_places(items: list[dict]) -> str:
    """ "2 x Butter Naan from Tandoor Point 12 and 1 x Rasmalai from Mithai Ghar 7"."""
    places = _by_place(items).items()
    return " and ".join(f"{_listed(dishes)} from {place}" for place, dishes in places)


def _the(items: list[dict]) -> str:
    """ "the Dosa from Dosa Hub 7", or "2 x Dosa from Dosa Hub 7"."""
    [first, *more] = items
    if more or first["quantity"] > 1:
        return _with_places(items)
    return f"the {first['name']} from {first['restaurant_name']}"


def _hello(state: State, runtime: Run) -> str:
    """How the first answer of a chat begins. After that we have met."""
    met = bool(state.get("history"))
    if is_greeting(state["heard"]):
        return state.get("hello") or f"{_to(runtime, 'Hey again' if met else 'Hi')}!"
    return "" if met else f"{_to(runtime, 'Happy to help')}."


async def _write_hello(state: State, runtime: Run, language: str) -> tuple[str, dict]:
    """A new greeting every time, by the model, and the usage. Empty if it's too slow, in
    another language, or says more than hello: what is in the cart, and what they can have, is for
    code to say."""
    name = runtime.context.name
    said = [m["text"].split("\n")[0] for m in state.get("history", []) if m["role"] == "assistant"]
    prompt = prompts.GREET.format(
        style=random.choice(prompts.GREETING_STYLES),
        language=prompts.LANGUAGES[language],
        # The model never gets the name: people choose it themselves.
        name=" Write NAME where their name goes, once." if name else "",
        when=datetime.now(rules.INDIA).strftime("It is %A, %-I %p"),
        met=f"Don't repeat what you said before: {json.dumps(said[-3:])}" if said else "",
    )
    messages = [SystemMessage(prompt), HumanMessage(state["message"])]
    try:
        async with asyncio.timeout(GREETING_SECONDS):
            answer, used = await runtime.context.model.act(messages, [REPLY])
    except Exception as error:  # a greeting is no reason to fail
        logger.warning("No greeting from the model (%s)", type(error).__name__)
        return "", {}
    words = answer.tool_calls[0]["args"].get("text") if answer.tool_calls else answer.text
    ours = is_ours(re.sub(r"\bNAME\b", "", str(words or "")), language)
    words = " ".join(str(words or "").replace("NAME", name).split())
    words = words if words[-1:] in "!.…" or not words[-1:].isalnum() else f"{words}!"
    fine = ours and 0 < len(words) <= 200 and not re.search(r"[?₹]|\d|\bRs\b", words)
    return words if fine and not claims_a_change(words) else "", add_usage({}, used)


def _which(items: list[dict]) -> str:
    """ "Dosa or Idli". Two restaurants can sell a dish of one name, so then it says whose."""
    names = [item["name"] for item in items]
    return " or ".join(
        item["name"] + (f" from {item['restaurant_name']}" if names.count(item["name"]) > 1 else "")
        for item in items
    )


def _cart_line(cart: dict) -> str:
    if not cart["items"]:
        return "empty"
    return f"{_with_places(cart['items'])}, Rs {cart['total']}, about {cart['eta_minutes']} minutes"


def wants_yes_or_no(state: State) -> bool:
    """Whether a yes or a no answers what we just asked, so that the web app can show buttons.
    Not for a preview, which `pending` stands for."""
    options = (state.get("offer") or {}).get("options", [])
    questions = ("pending_diet", "pending_more", "pending_limit", "pending_sure", "did_you_mean")
    return len(options) == 1 or any(state.get(question) for question in questions)


# --- route: read the message, then decide ---


async def begin(state: State) -> dict:
    """Disarm whatever last turn offered, before anything that can fail. A later "yes"
    must never answer an older question than the one just shown."""
    keys = ("pending", "pending_diet", "pending_more", "pending_limit", "pending_count")
    keys += ("pending_sure", "offer", "places", "asked")
    offered = {k: state.get(k) for k in keys}
    for option in (offered["offer"] or {}).get("options", []):
        # Chats from before 26 December 2026 have these next to the dishes, not in each.
        whole = ("restaurant_id", "restaurant_name", "price")
        known = {"price": 0} | {key: option[key] for key in whole if key in option}
        option["items"] = [known | item for item in option["items"]]
    return {"offered": offered, **dict.fromkeys(keys)}


async def route(state: State, runtime: Run) -> dict:
    tools = runtime.context.tools
    earlier = [said["text"] for said in state.get("history", []) if said["role"] == "user"]
    if (language := language_to_use(state["message"], earlier)) != "English":
        runtime.context.emit({"type": "language", "language": language})  # see hindi.py
    message = put_right(state["message"])
    offered = state["offered"]
    pending, off_diet = offered["pending"], offered.get("pending_diet")
    offer = offered.get("offer")
    fresh: dict[str, Any] = {
        "heard": message,
        "hello": "",
        "pending": None,
        "pending_diet": None,
        "pending_more": None,
        "pending_limit": False,
        "pending_count": None,
        "pending_sure": None,
        "counts": {},
        "offer": None,
        "places": None,
        "asked": False,
        "did_you_mean": False,
        "learned": [],
        "reply": [],
        "scratch": [],
        "rounds": 0,
        "changed": False,
        "seen": {},
        "wanted": {},
        "usage": {},
        "request": {},
    }
    says_ok = is_yes(message) or goes_ahead(message)
    if pending and (is_yes(message) or says_ok and pending.get("made_sure")):
        return {**fresh, "pending": pending, "next": "confirm"}
    # "Ok" and "order now?" are less than a yes, and this costs money.
    if pending and (says_ok or asks_whether_to(message)):
        question = f"Shall I place the order for Rs {pending['total']} now?"
        reply = _say(fresh, runtime, question)
        return {**fresh, "pending": pending | {"made_sure": True}, "reply": reply, "next": "finish"}

    cart = (await tools.call("view_cart")).data
    if back := await _allow_again(state, fresh, runtime, message, cart, offered):
        return back
    if cart["items"] and asks_total(message) and not offer:
        # The bill has it. Shown once more, so that the yes after it is to what they just saw.
        return {**fresh, "cart": cart, "request": {"intent": "checkout"}, "next": "checkout"}
    if (sure := offered.get("pending_sure")) and says_ok:
        return {**fresh, "cart": cart, "request": {**sure, "sure": True}, "next": "manage"}
    if is_done_choosing(message) and not _asks_too_much(offer):
        if cart["items"]:  # "nothing else"
            return {**fresh, "cart": cart, "request": {"intent": "checkout"}, "next": "checkout"}
        reply = _say(fresh, runtime, "Okay. Tell me when you'd like something to eat.")
        return {**fresh, "cart": cart, "reply": reply, "next": "finish"}
    if orders_the_rest(message) and not offered["asked"] and not offer:
        return {**fresh, "cart": cart, "request": {"intent": "checkout"}, "next": "checkout"}
    if orders_the_rest(message) and message.lower().strip().startswith("no") and cart["items"]:
        return {**fresh, "cart": cart, "request": {"intent": "checkout"}, "next": "checkout"}
    if counted := _count_only(fresh, runtime, message, cart, offered):
        return {**fresh, "cart": cart, **counted}
    if is_no(message):
        return {**fresh, "cart": cart, "request": {"intent": "decline"}, "next": "manage"}
    anyway = says_anyway(message) and not offer or offered.get("pending_limit") and says_ok
    if anyway and cart["items"]:
        limits = dict(state.get("limits", {}))
        if _is_over(cart, limits):
            limits["max_total"] = None
        if offered.get("pending_limit"):  # we asked, and named the amount
            fresh["agreed_total"] = cart["total"]
        asks = {"cart": cart, "limits": limits, "request": {"intent": "checkout"}}
        return {**fresh, **asks, "next": "checkout"}
    if says_ok and (places := offered.get("places")):
        reply = _say(fresh, runtime, "Which one? Say its number or its name.")
        return {**fresh, "cart": cart, "places": places, "reply": reply, "next": "finish"}
    if (
        goes_ahead(message)
        and state.get("history")
        and not (cart["items"] or any(offered.values()))
    ):
        reply = _say(fresh, runtime, "Okay. Tell me when you'd like something to eat.")
        return {**fresh, "cart": cart, "reply": reply, "next": "finish"}
    # What they asked for before this message
    last = (offer or {}).get("request") or state.get("request") or {}
    if greets := is_greeting(message):
        fresh["hello"], fresh["usage"] = await _write_hello(state, runtime, language)
    if offer and not greets:
        options = offer["options"]
        only = options[0] if len(options) == 1 else None
        # "Order it", with a dish on offer and others in the cart, is about those.
        to_the_cart = is_yes_to_an_order(message) and cart["items"] and not _asks_too_much(offer)
        agrees = (says_ok or takes_it(message) or says_anyway(message)) and not to_the_cart
        # "Add it", after a question about one of them, means that one.
        picked = agrees and (offer.get("about") or only) or shown.picked(message, options)
        count = only_count(message)
        single = only and len(only["items"]) == 1 and not (to_the_cart or _asks_too_much(offer))
        if single and count and not count.more:  # "yes, 2 please"
            picked = {**only, "items": [{**only["items"][0], "quantity": count.number}]}
        if picked:
            return {**fresh, "cart": cart, **_take(picked, offer), "next": "add"}
        if (most := asks_which_is(message)) and len(options) > 1:
            return {
                **fresh,
                "cart": cart,
                "request": last,
                **_the_most(fresh, runtime, offer, most),
            }
        if agrees:
            return {**fresh, "cart": cart, "request": last, **_which_one(fresh, runtime, offer)}
    now = state | {"heard": message}
    if about_us := await _recall(runtime, message, cart) or await _forget(now, runtime, cart):
        return {**fresh, "cart": cart, "request": last, **about_us}
    # "Is it nut free?" asks what is in a dish. It says nothing about what they can't have.
    asks_label = labels.is_question(message)
    only_asks = asks_label and not labels.tells_an_allergy(message)
    if only_asks and (said := labels.answer(message, cart["items"], offer)):
        now = {**fresh, "reply": _say(fresh, runtime, said)}
        kept = {"request": last, "asked": bool(offer)}
        if offer:
            now |= _still_open(state | now, runtime, {**offer, "request": last}, False)
            kept.pop("offer", None)
        return {**now, "cart": cart, **kept, "next": "finish"}

    told, tells = memory.read(message), remembering.only_tells(message)
    settles = remembering.only_rules_out(message)  # "avoid soy": for this chat
    if told.eats_eggs and cart["limits"]["diet"] == "eggetarian":  # so there is nothing new
        told = replace(told, facts=tuple(fact for fact in told.facts if fact.kind != "diet"))
    limits = dict(state.get("limits", {}))
    if remembered := runtime.context.memories.diet:  # counts in every chat, until they say no
        limits.setdefault("diet", remembered)
    listing = wants_restaurant_list(message)
    place = picked_place(message, offered.get("places") or [])
    lifts, about_shown = only_lifts_limits(message), False
    whole_menu = not listing and wants_menu(message)
    wish = ""  # what kind of list they want, if the model says so
    occasion = last.get("occasion") if offer and is_more(message) else None
    if listing or whole_menu:
        request = Request(intent="menu", has_food_signal=False)
    elif place:
        request = Request(intent="menu", restaurant=place, has_food_signal=True)
    elif off_diet and says_ok:
        request = Request(**off_diet | {"agrees": True})
    elif offered["pending_more"] and says_ok:
        intent = "checkout" if is_yes_to_an_order(message) else "order"
        request = Request(intent=intent, has_food_signal=False)
    elif greets or (is_vague(message) and not cart["items"] and not any(offered.values())):
        request = Request(intent="order", has_food_signal=False)  # "hi": show picks
    elif is_checkout(message) or (offer and is_yes_to_an_order(message)):
        request = Request(intent="checkout", has_food_signal=True)
    elif lifts:  # "no limit": the same as before, but without one
        request = _again(last)
    elif _wants_others(message, bool(offer)) or leaves_it_to_us(message):
        goes_on_with = last if offer and last.get("intent") in ("order", "menu") else {}
        request = Request(**{"intent": "menu", "has_food_signal": True} | goes_on_with)
        request.intent, request.agrees = "menu", False
        if request.diet == "nonveg" and cart["limits"]["diet"] != "nonveg":
            request.diet = None  # they know by now that they can't have it
        if not (is_more(message) or wants_one(message)):  # "anything else?", "suggest something"
            request.dishes = []
        if wants_change(message) or asks_for_theirs(message):  # "what else do they have?"
            request.cuisine = request.spice = request.restaurant = None
    elif settles or tells and not told.avoid:  # an allergy is worth a second look, by the model
        request = Request(intent="menu", has_food_signal=True)
    elif runtime.context.moment and (asked := occasions.read(message)):  # "breakfast ideas"
        occasion = asked.occasion
        request = Request(intent="menu", has_food_signal=True, diet=asked.diet)
        request.max_eta_minutes = asked.max_eta_minutes
    else:
        names = {"user": "User", "assistant": "Genie"}
        earlier = [f"{names[m['role']]}: {m['text']}" for m in state.get("history", [])]
        in_cart = closest(message, cart["items"])[0]
        request = plainly.read(message, answers=bool(offered["asked"] and not offer or in_cart))
        if not request:
            request, used = await runtime.context.model.understand(
                prompts.UNDERSTAND.format(cart=_cart_line(cart)),
                prompts.CONVERSATION.format(
                    earlier="\n".join(earlier) or "none", message=state["message"]
                ),
            )
            fresh["usage"] = add_usage({}, used)
        request.language = language  # code decides, not the model
        if request.intent in ("suggest", "more", "restaurants"):
            wish, request.intent = request.intent, "menu"
        if request.restaurant and not is_a_name(request.restaurant):
            request.restaurant, request.has_food_signal = None, True  # "the best rated one"
        # A dish called "non veg" is no dish either. _read_nonveg sees to those words.
        named = (dish for dish in request.dishes if rules.split_nonveg(dish)[0])
        request.dishes = [dish for dish in named if names_a_dish(dish)]
        await _spot_restaurant_number(tools, request, message)
        if request.intent in ("set_quantity", "edit") and is_question(message):
            request.intent = "other"  # which can't change the cart
        if cart["items"] and not is_question(message):
            fresh["counts"] = changes(message, cart["items"]).counts
            if fresh["counts"] and request.intent in ("checkout", "other", "order"):
                request.intent = "edit"  # "yes, and make the roll two, and add a coke"
        if only_asks:
            request.new_allergens = []
        _read_nonveg(request, message, limits, last, cart["limits"]["diet"])
        listing = _asks_where(request, message, wish, offer)
        if wish == "restaurants" and offer and not listing:  # "which restaurant is it from?"
            request.intent = "other"
        if listing:
            request.intent = "menu"
        elif shown.is_narrowed(request, message, offer):
            _go_on(request, last)
        elif about_shown := shown.is_asked_about(request, message, offer, last):
            request.diet = None  # "is it veg?" doesn't ask for anything
    if tells or settles:
        request = _to_go_with(told, last if offer else {}, request.new_allergens)
    # "Non veg" is no allergy, whatever the model says. It's a diet.
    diets = [each for each in request.new_allergens if rules.is_a_diet(each)]
    request.new_allergens = [each for each in request.new_allergens if each not in diets]
    refused = rules.refuses_nonveg(message)
    if any(rules.split_nonveg(each.replace("_", " "))[1] for each in diets):
        refused = refused or not (only_asks or rules.wants_nonveg(message))
    if refused:
        request.diet = "veg"
        if settles:  # "chicken biryani", from before, is over
            request.dishes = [dish for dish in request.dishes if not _MEAT.search(dish.lower())]
    elif rules.refuses_vegan(message) and request.diet == "veg":
        request.diet = None
    request.diet = told.diet or request.diet

    mentioned = [] if only_asks else rules.mentioned_allergens(message)
    stated = set(allergen_names([*request.new_allergens, *mentioned]))
    # What they can't have themselves goes into the profile, which the server always checks. So if
    # they take it out there, this chat doesn't hold on to it.
    stated = {each for each in stated if not memory.avoids([each]) <= set(told.avoid)}
    allergens = sorted({*state.get("allergens", []), *stated})

    # "No limit" from earlier is over once the server holds none: the cart was emptied or the
    # limit turned back on. Sending it again would switch the limit off again.
    if limits.get("max_total", 0) is None and cart["limits"]["max_total"] is None:
        del limits["max_total"]
    for limit in rules.limits_taken_back(message):
        limits[limit] = None
        if str(getattr(request, limit)) not in message:  # the model may repeat the old one
            setattr(request, limit, None)
    if request.max_total == cart["total"] and str(cart["total"]) not in message:
        request.max_total = None  # models have taken the total for a limit
    request.max_total = request.max_total or rules.stated_limit(message)
    if request.max_total and request.max_total > 0:
        limits["max_total"] = request.max_total
    if request.max_eta_minutes and request.max_eta_minutes > 0:
        limits["max_eta_minutes"] = request.max_eta_minutes
    if limits.get("max_total", 0) is not None:  # so what they agreed to without one is over too
        fresh["agreed_total"] = 0
    # With a butter chicken in the cart, "what veg dishes do you have?" is about those dishes, and
    # not about the chicken.
    for_now = request.diet in ("veg", "jain") and not (told.diet or refused or sets_a_diet(message))
    for_now = for_now and any(not _diet_allows(request.diet, item) for item in cart["items"])
    if request.diet == "nonveg" or told.eats_everything:
        limits["diet"] = None  # "non-veg" is a wish, not a rule: they can have a lassi with it
    elif (
        request.diet and not for_now and limits.get("diet") != "jain"
    ):  # Jain is the stricter one, so it stays
        limits["diet"] = "jain" if re.search("jain|जैन", message.lower()) else request.diet

    note = await _learn(runtime, told, tells, cart["limits"]["diet"])
    if settles:
        note = remembering.ruled_out(message)
        tells = True  # from here on it is the same: the list they had, now with that in mind
    # Only a diet they ask for now. If they put a chicken dish in by hand since, they meant it.
    diet = limits.get("diet") if request.diet and not for_now else None
    cart, removed = await _drop_unsafe(tools, runtime, cart, allergens, diet, told.avoid)
    may_add = not occasion and _may_add(request, message, cart)
    if about_shown and not may_add:
        request.intent = "other"
    if not (may_add or occasion or tells or asks_to_look(message)):
        # "Did you mean Spice Point 50?" "Yes": then what they asked for before that still counts.
        ours = off_diet or (last if offered["asked"] or lifts else None)
        # A yes to a dish the model suggested in words, or a dish as an answer to "something else?"
        agreed = request.agrees and request.intent in ("order", "edit") and state.get("history")
        more = offered["pending_more"] and request.dishes
        may_add = bool(more or (agreed if ours is None else ours.get("add")))
    update = {
        **fresh,
        "allergens": allergens,
        "limits": limits,
        "cart": cart,
        "request": {
            **request.model_dump(),
            **{"add": may_add, "wish": wish, "whole": whole_menu, "occasion": occasion},
        },
        "learned": [[fact.kind, fact.value] for fact in told.facts],
        "changed": bool(removed),
    }
    for line in [note, *removed] if note else removed:
        update["reply"] = _say(update, runtime, line)
    if asks_label and (said := labels.answer(message, cart["items"], offer)):
        reply = _say(update, runtime, said)  # "is this safe for my egg allergy?"
        return {**update, "offer": offer, "reply": reply, "next": "finish"}

    if _asks_too_much(offer) and (lifts or request.max_total):  # "add it anyway?" "Up to 700"
        named = _is_specific(request.model_dump()) and not lifts
        if not (named or asks_to_look(message)):
            taken = _take({**offer["options"][0], "asked_first": None}, offer)
            return {**update, **taken, "next": "add"}  # which asks again if it's still too much
    if tells and offered["pending"] and cart["items"]:  # they were about to say yes
        return {**update, "changed": True, "next": "checkout"}
    if tells and not offer and cart["items"]:
        reply = _say(update, runtime, "Would you like to add something else?")
        return {**update, "pending_more": True, "reply": reply, "next": "finish"}
    if listing:
        return {**update, "next": "restaurants"}
    if off_diet and request.agrees and not request.dishes:
        request.dishes = off_diet["dishes"]
        update["request"]["dishes"] = request.dishes
    if not removed and (dish := await _against_diet(tools, request, limits, allergens)):
        if tells:  # the dish is the one they were looking at before they told us
            update["request"]["dishes"] = request.dishes = []
        elif not (off_diet and request.agrees):
            diet = rules.DIET_NAMES[limits["diet"]]
            why = f"You asked for {diet} food"
            if limits["diet"] == runtime.context.memories.diet:
                why = f"You told me you're {diet}"
            question = f"{why}, so I've left out the {dish}. Would you like it after all?"
            reply = _say(update, runtime, question)
            return {**update, "pending_diet": update["request"], "reply": reply, "next": "finish"}
        else:
            limits["diet"] = None

    if greets and (greeting := _greet(state | update, runtime, offer)):
        # What they asked for before still counts: "no limit", or "cheaper" non-veg.
        return {**update, "request": last, **greeting}
    if about_shown and not may_add and not (cart["items"] and request.max_total):
        # The list stays open, so that "add it" and "3" still work after the answer.
        nothing = {"dishes": [], "cuisine": None, "spice": None, "restaurant": None}
        question = {**update["request"], **nothing}
        return {**update, "request": question, "offer": {**offer, "request": last}, "next": "look"}
    decision = await _decide(runtime, request, message, offered, state | update, last)
    return {**update, **decision}


def _count_only(state: State, runtime: Run, message: str, cart: dict, offered: dict) -> dict | None:
    """ "2 kar do", "one more", "make the paneer three and drop the naan": plain enough for code.
    A model has lost such changes, or said that it made them."""
    items, offer = cart["items"], offered.get("offer")
    if not items or _asks_too_much(offer) or offered.get("places"):
        return None

    def change(counts: dict[str, int]) -> dict:
        return {"request": {"intent": "set_quantity", "counts": counts}, "next": "quantity"}

    if waiting := offered.get("pending_count"):  # which one was it?
        named, _ = closest(message, items)
        if not named:
            named = [items[number] for number in numbers_said(message, len(items))]
        if len(named) == 1:
            count = Count(**waiting)
            return change({named[0]["dish_id"]: count.of(named[0]["quantity"])})
    count = only_count(message)
    if count and not offer and not (offered["asked"] and not offered.get("pending")):
        if count.every or len(items) == 1:
            return change({item["dish_id"]: count.of(item["quantity"]) for item in items})
        question = _say(state, runtime, f"Which one: {_which(items)}?")
        waiting = {"number": count.number, "more": count.more}
        return {"pending_count": waiting, "asked": True, "reply": question, "next": "finish"}
    listed = [item for option in (offer or {}).get("options", []) for item in option["items"]]
    asked = changes(message, items)
    if not asked.whole and not offer:  # "make the Dosa Co one 2"
        found = places.spots(message, [item["restaurant_name"] for item in items])
        names = {name for spot in found for name in spot.names}
        there = [item for item in items if item["restaurant_name"] in names]
        if len(found) == 1 and len(there) == 1:
            rest = f"{message[: found[0].start]} {message[found[0].end :]}"
            asked = of_the_one(rest, there[0]["dish_id"])
    if asked.whole and not closest(message, listed)[0]:
        return change(asked.counts)
    return None


def _wants_others(message: str, of_a_list: bool) -> bool:
    """ "Show more", "anything else?": not what this chat has shown already. But if they weren't
    choosing from a list, "another one" may be one more of the same."""
    if not of_a_list and "another" in message.lower():
        return False
    return is_more(message) or asks_for_something_else(message)


def _asks_where(request: Request, message: str, wish: str, offer: dict | None) -> bool:
    """ "Chinese restaurants", "where can I order from?": places to choose from, not dishes. But
    "which restaurant is it from?" is about a dish we showed."""
    if request.dishes or request.restaurant or asks_for_it(message):
        return False
    if asks_for_restaurants(message):
        return bool(wish) or request.intent in ("menu", "order")
    about_shown = offer and re.search(
        r"\b(?:it|this|that|these|those|they|ones?)\b", message.lower()
    )
    return wish == "restaurants" and not about_shown


def _asks_too_much(offer: dict | None) -> bool:
    """Whether we just asked "add it anyway?", about a dish that takes them over their limit."""
    return bool(offer) and any(option.get("asked_first") for option in offer["options"])


def _take(option: dict, offer: dict) -> dict:
    """What `add` needs: the dish, what makes room for it, and what else they had asked for."""
    taken = {"options": [option], "instead_of": offer.get("instead_of") or []}
    return {"offer": taken, "request": offer.get("then") or {}}


def _which_one(state: State, runtime: Run, offer: dict) -> dict:
    """A yes to a list doesn't say to what. Ask, and keep the list."""
    text = "Which one would you like? Say its number, or tell me a dish, a mood or a budget."
    return {
        "offer": offer,
        "asked": True,
        "reply": _say(state, runtime, text),
        "next": "finish",
    }


def _the_most(state: State, runtime: Run, offer: dict, by: str) -> dict:
    """The cheapest or the fastest of the dishes shown. "Add it" then means that one."""
    values = {"price": lambda o: o["items"][0]["price"], "eta_minutes": lambda o: o["eta_minutes"]}
    first = min(offer["options"], key=values[by])
    text = f"The cheapest of those is {_the(first['items'])}, for Rs {first['items'][0]['price']}."
    if by == "eta_minutes":
        text = f"The fastest of those is {_the(first['items'])}, in about {first[by]} minutes."
    return {
        "offer": {**offer, "about": first},
        "asked": True,
        "reply": _say(state, runtime, f"{text} Would you like it?"),
        "next": "finish",
    }


_MEAT = re.compile(r"\b(?:chicken|mutton|lamb|meat|fish|prawn|crab|keema|gosht|egg)s?\b")

# What models have made of "can you add a dosa to my cart?"
_MISREAD = ("menu", "other", "set_quantity", "checkout")


def _may_add(request: Request, message: str, cart: dict) -> bool:
    """Whether they asked for something to go into the cart. Words decide, not the model: "show me
    butter chicken" only wants to see it. It also corrects the intent, if words say so."""
    new = _not_in_cart(request.dishes, cart)
    asked = asks_for_it(message, request.dishes)
    # "Get me something for dinner" asks for it too, but "get me the menu" doesn't.
    open_wish = request.intent == "menu" and not asks_to_look(message)
    if asked and (open_wish or new and request.intent in _MISREAD):
        request.intent = "order"
    elif request.intent == "other":  # "do you have a dosa?", "what do you recommend?"
        wants_ideas = asks_for_ideas(message) or asks_for_something_else(message)
        # "Jain food, gluten free" is a wish too, but "is it jain?" is a question.
        wants_food = request.diet and re.search(r"\bfood\b|\bkhana\b|खाना", message.lower())
        wants_ideas = wants_ideas or wants_food and "?" not in message
        lists = asks_to_see(message) if new else not request.dishes and wants_ideas
        request.intent = "menu" if lists else "other"
    if request.intent == "menu":
        return False
    return asked or bool(cart["items"]) and asks_to_swap(message)


def _go_on(request: Request, last: dict) -> None:
    """ "Cheaper ones?" is about the dishes they were just looking at."""
    looked = last.get("intent") in ("order", "menu") and request.intent in (
        "order",
        "menu",
        "other",
    )
    if looked and not _is_specific(request.model_dump()):
        request.intent = "menu"
        for field in _SPECIFICS:
            setattr(request, field, last.get(field) or getattr(request, field))


_SPECIFICS = ("dishes", "cuisine", "restaurant", "spice")


def _is_specific(request: dict) -> bool:
    """Whether they said what they want to see."""
    return any(request.get(field) for field in _SPECIFICS)


async def _learn(runtime: Run, told: Told, tells: bool, profile_diet: str) -> str:
    """Remember what they said about themselves. Returns what to say about it."""
    if not told:
        return ""
    new = await runtime.context.memories.learn(told)
    if new:
        runtime.context.emit({"type": "memory"})  # the web app shows these, and the allergies
    note = remembering.noted(new) or (remembering.known(told) if tells else "")
    if told.eats_everything and profile_diet != "nonveg":
        note = (
            f"Your profile says {rules.DIET_NAMES[profile_diet]}, so I keep to that. "
            "You can change it there."
        )
    if told.eats_eggs and profile_diet != "eggetarian":
        eggs = "If you eat eggs, choose Eggetarian in your profile."
        note = f"{note} {eggs}".strip()
    return note


def _to_go_with(told: Told, last: dict, new_allergens: list[str]) -> Request:
    """What to show someone who only said what they like: the list they were looking at, now with
    that in mind, or else dishes like it."""
    if last.get("intent") in ("order", "menu"):
        wish = {**last, "agrees": False}
    else:
        spice = next((fact.value for fact in told.facts if fact.kind == "spice"), None)
        likes = [fact.value for fact in told.facts if fact.kind == "likes"]
        wish = {"has_food_signal": True, "dishes": likes, "spice": spice}
    return Request(**wish | {"intent": "menu", "new_allergens": new_allergens})


async def _recall(runtime: Run, message: str, cart: dict) -> dict | None:
    """ "What do you remember about me?" Code answers, so that it's exact."""
    if not remembering.asks_what_we_know(message):
        return None
    repeat = Request(intent="other", has_food_signal=False, repeat="usual")
    order = await _earlier_order(runtime.context.tools, repeat)
    usual = _with_places(order["items"]) if order else ""
    memories = runtime.context.memories
    known = remembering.all_we_know(memories.facts, cart["limits"], usual, memories.habits)
    text = f"{_to(runtime, "Here's what I know about you")}:\n{known}"
    return {"reply": _say({}, runtime, text), "next": "finish"}


async def _forget(state: State, runtime: Run, cart: dict) -> dict | None:
    """ "Forget the mushrooms", "forget everything", or "forget that" about what we just learned."""
    memories, message = runtime.context.memories, state["heard"]
    learned = [Fact(*fact) for fact in state.get("learned") or []]
    names = [item["name"] for item in cart["items"]]
    facts = remembering.to_forget(message, memories.facts, learned, names)
    if facts is None:
        return None
    limits = dict(state.get("limits", {}))
    if not facts:
        text = "I hadn't remembered anything about that."
    else:
        text = f"Okay, I've forgotten that {memory.in_words(facts)}."
        await memories.forget(facts)
        runtime.context.emit({"type": "memory"})
        if any(fact.kind == "diet" for fact in facts):
            limits.pop("diet", None)
        if not memories.facts:
            text += " Your profile is as it was: your diet, allergies and budget."
    return {"limits": limits, "reply": _say({}, runtime, text), "next": "finish"}


async def _allow_again(
    state: State, fresh: dict, runtime: Run, message: str, cart: dict, offered: dict
) -> dict | None:
    """ "Dairy is fine again", "remove the no gluten option". For this chat: what is in the profile
    stays there."""
    avoided = {*state.get("allergens", []), *allergen_names(cart["limits"]["allergens"])}
    limits = dict(state.get("limits", {}))
    diet = limits.get("diet", runtime.context.memories.diet)
    back = allowing.read(message, sorted(avoided), bool(diet))
    if not back:
        return None
    in_profile = set()
    if back.allergens:
        in_profile = await runtime.context.memories.allow_again(back.allergens)
        runtime.context.emit({"type": "cart"})
        cart = (await runtime.context.tools.call("view_cart")).data
    if back.diet:
        limits["diet"] = None
    offer = offered.get("offer")
    last = (offer or {}).get("request") or state.get("request") or {}
    request = _to_go_with(Told(), last if offer else {}, [])
    request.agrees = False
    if back.diet and request.diet in ("veg", "jain"):
        request.diet = None
    update = {
        **fresh,
        "allergens": [a for a in state.get("allergens", []) if a not in back.allergens],
        "limits": limits,
        "cart": cart,
        "request": {**request.model_dump(), "add": False, "wish": "", "whole": False},
    }
    update["reply"] = _say(
        update, runtime, remembering.allowed(back.allergens, in_profile, back.diet and diet)
    )
    if offered["pending"] and cart["items"]:  # they were about to say yes
        return {**update, "changed": True, "next": "checkout"}
    if cart["items"] and not offer:
        reply = _say(update, runtime, "Would you like to add something else?")
        return {**update, "pending_more": True, "reply": reply, "next": "finish"}
    return {**update, **await _decide(runtime, request, message, offered, state | update, last)}


def _greet(state: State, runtime: Run, offer: dict | None) -> dict | None:
    """Answer "hello" with where we were, if we were anywhere. It changes nothing."""
    cart = state["cart"]
    if items := cart["items"]:
        names = [item["name"] if item["quantity"] == 1 else _listed([item]) for item in items]
        count = sum(item["quantity"] for item in items)
        what = " and ".join(names) if len(names) < 3 else f"{count} dishes"
        again = bool(state.get("history"))
        text = (
            f"{_hello(state, runtime)} You {'have' if again else 'still have'} {what} in your "
            "cart. Would you like to add something else?"
        )
        waiting = {"pending_more": True}
    elif not offer:
        return None
    elif len(offer["options"]) > 1:
        text = (
            f"{_hello(state, runtime)} Still choosing? Take one of the dishes above, or tell "
            "me a dish, a mood or a budget."
        )
        waiting = {"offer": offer, "asked": True}
    else:
        text = f"{_hello(state, runtime)} {_would_you_like(offer['options'][0])}"
        waiting = {"offer": offer, "asked": True}
    return {**waiting, "reply": _say(state, runtime, text), "next": "finish"}


def _would_you_like(option: dict) -> str:
    return option.get("question") or f"Would you like {_the(option['items'])}?"


def _again(last: dict) -> Request:
    """The last request without its limits, if it was for food or a menu."""
    if last.get("intent") not in ("order", "menu"):
        return Request(intent="other", has_food_signal=False)
    return Request(**{**last, "agrees": False, "max_total": None, "max_eta_minutes": None})


def _read_nonveg(
    request: Request, message: str, limits: dict, last: dict, profile_diet: str
) -> None:
    """Whether they want to see only non-veg: now, or since their last message if this one just
    narrows it down ("cheaper", "anything else?")."""
    wants_food = request.intent in ("order", "menu", "edit") or goes_on(message)
    # In "veg manchurian please", it's a part of the name, and models have taken it for a diet.
    rest = message.lower()
    for name in request.dishes:
        rest = rest.replace(name.lower(), " ")
    if request.diet == "veg" and "veg" in message.lower() and "veg" not in rest:
        request.diet = None
    if rules.wants_nonveg(message):  # the model may have seen only the "veg" in it
        request.diet = "nonveg" if wants_food else None
    elif request.diet == "nonveg" and limits.get("diet"):
        request.diet = None  # only plain words lift a diet they asked for earlier, not a guess
    elif wants_food and profile_diet == "nonveg" and _only_nonveg(last):
        names_something = request.dishes or request.cuisine or request.restaurant or request.diet
        if not names_something and not asks_for_everything(message):
            request.diet = "nonveg"


def _only_nonveg(request: dict) -> bool:
    """In "a non-veg biryani and a lassi", it isn't said of the lassi."""
    return request.get("diet") == "nonveg" and len(request.get("dishes") or []) < 2


async def _spot_restaurant_number(tools: McpTools, request: Request, message: str) -> None:
    """Restaurants have names like "Dosa Darbar 58". The model has taken that for a Rs 58 limit."""
    number = str(request.max_total)
    # Said twice, as in "Dosa Darbar 100, under 100", it is a limit as well.
    if not request.restaurant or re.findall(r"\d+", message).count(number) != 1:
        return
    nearby = await tools.call("search_restaurants", limit=30)
    for name in (r["name"] for r in nearby.data["restaurants"]):
        if name.endswith(f" {number}") and name.lower() in message.lower():
            request.restaurant, request.max_total = name, None


def _diet_allows(diet: str | None, dish: dict) -> bool:
    """A diet asked for in chat. The profile's own diet is enforced by the server."""
    return diet is None or rules.diet_allows(diet, dish["veg_type"], dish["jain_friendly"])


async def _against_diet(
    tools: McpTools, request: Request, limits: dict, allergens: list[str]
) -> str | None:
    """A dish the user names now, but that the diet they asked for earlier rules out."""
    diet = limits.get("diet")
    if not diet or request.intent not in ("order", "edit", "menu"):
        return None
    for name in request.dishes:
        search = {"query": name, "exclude_allergens": allergens, "limit": 30}
        for only in ({"veg_only": True}, {}):
            found = await tools.call("search_restaurants", **search, **only)
            dishes = [d for r in found.data["restaurants"] for d in r["matching_dishes"]]
            if any(_diet_allows(diet, d) for d in dishes):
                break  # there is one that suits them
        else:
            if dishes:
                return name
    return None


async def _drop_unsafe(
    tools: McpTools,
    runtime: Run,
    cart: dict,
    allergens: list[str],
    diet: str | None,
    in_profile: tuple[str, ...] = (),
) -> tuple[dict, list[str]]:
    """Take out anything already in the cart that a newly stated allergy or diet rules out."""
    avoid = rules.parse_allergens([*allergens, *in_profile])
    removed = []
    for item in list(cart["items"]):
        if hits := rules.allergen_hits(avoid, item["name"], item["allergens"]):
            reason = f"it has {', '.join(hits)}"
        elif not _diet_allows(diet, item):
            reason = f"it isn't {rules.DIET_NAMES[diet]}"
        else:
            continue
        result = await tools.call(
            "add_to_cart",
            dish_id=item["dish_id"],
            quantity=0,
            mode="set",
            exclude_allergens=allergens,
        )
        if result.ok:
            cart = result.data
            runtime.context.emit({"type": "cart"})
            removed.append(f"I removed {item['name']}: {reason}.")
    return cart, removed


async def _earlier_order(tools: McpTools, request: Request) -> dict | None:
    """The order they want again: their usual, or the last one."""
    dish = next(iter(request.dishes), None)
    if request.restaurant:
        lookups = [{"usual": True, "query": request.restaurant}]
    elif request.repeat == "last":
        lookups = [{}]
    elif dish:  # "my usual biryani" has it, "my usual and a coke" may not
        lookups = [{"usual": True, "query": dish}, {"usual": True}]
    else:
        lookups = [{"usual": True}]
    for lookup in lookups:
        found = await tools.call("track_order", **lookup)
        if found.ok:
            items, place = found.data["items"], (request.restaurant or "").lower()
            # "My usual from Chaat Hub 1" leaves out what was from elsewhere in that order.
            these = [i for i in items if place in i["restaurant_name"].lower()] or items
            return {"items": these, "times": found.data["times"] or 1}
    return None


def _usual(order: dict) -> str:
    """ "Your usual from Meghana's (1 x Biryani, Rs 250)". Once isn't a habit yet."""
    if order["times"] < 2:
        return f"Would you like {_with_places(order['items'])} again"
    total = sum(item["price"] * item["quantity"] for item in order["items"])
    places = memory.and_(list(_by_place(order["items"])))
    return f"Your usual from {places} ({_listed(order['items'])}, Rs {total})"


def _taken(
    request: Request, message: str, offer: dict | None, last: dict, may_add: bool
) -> dict | None:
    """The dish they take from what we offered, in their own words: "the paneer one"."""
    options, about = (offer["options"], offer.get("about")) if offer else ([], None)
    takes = request.agrees or request.intent in ("order", "edit", "set_quantity", "menu")
    if not takes or turns_down(message) or asks_to_look(message) and not may_add:
        return None
    numbers = numbers_said(message, len(options))
    if numbers and request.intent != "set_quantity":  # "I'll go with the second one"
        return shown.together([options[number] for number in numbers])
    old = request.refers_to if asks_to_swap(message) and request.dishes else None
    names = [name.lower() for name in (*request.dishes, request.refers_to) if name and name != old]
    if not may_add:  # "no limit" and "cheaper?" are about the dish of before. They don't take it.
        before = {dish.lower() for dish in last.get("dishes") or []}
        names = [name for name in names if name not in before or mentions(message, name)]
    place = (request.restaurant or "").lower()
    named = []
    for option in options:
        dishes = " ".join(item["name"].lower() for item in option["items"])
        places = " ".join(item["restaurant_name"].lower() for item in option["items"])
        if place in places and any(name in dishes for name in names):
            named.append(option)
    # "Butter chicken" doesn't say which, if we listed three. "Add butter chicken" takes the first.
    if len(named) == 1 or named and may_add:
        return about if about in named else named[0]
    # "yes, and a coke" says yes to a single dish, but not to a list.
    single = options[0] if len(options) == 1 else about
    return single if request.agrees else None


async def _still_fits(tools: McpTools, order: dict, update: dict) -> bool:
    """Whether they could have all of an earlier order today. Asked before we suggest it."""
    avoid, most = rules.parse_allergens(update["allergens"]), update["limits"].get("max_total")
    if most and sum(i["price"] * i["quantity"] for i in order["items"]) > most:
        return False
    for dishes in _by_place(order["items"]).values():
        menu = await tools.call("get_menu", restaurant_id=dishes[0]["restaurant_id"])
        fits = {d["id"] for d in menu.data["dishes"] if _suits(d, avoid, update["limits"])}
        if not menu.data["deliverable"] or any(i["dish_id"] not in fits for i in dishes):
            return False
    return True


def _meant(items: list[dict], name: str | None) -> list[dict]:
    """The dishes of the cart that a name stands for. All of them, if it stands for none."""
    return [item for item in items if (name or "").lower() in item["name"].lower()] or items


async def _decide(
    runtime: Run, request: Request, message: str, offered: dict, update: dict, last: dict
) -> dict:
    """Ask one question, show dishes, or act. `update` is what this turn knows so far, and `last`
    what they asked for before."""
    tools = runtime.context.tools
    was_asked = bool(offered["asked"]) and not is_greeting(message)  # "hello" is no answer
    offer, may_add = offered.get("offer"), update["request"]["add"]

    def ask(question: str) -> dict:
        return {"next": "finish", "asked": True, "reply": _say(update, runtime, question)}

    cart = update["cart"]
    intent = request.intent
    items = cart["items"]
    if intent in ("track", "cancel", "view_cart", "decline", "empty_cart"):
        if intent == "cancel" and offered["pending"] and not request.order_id:
            intent = "decline"  # "cancel that" before it was ever placed
        if intent == "view_cart" and offered["pending"] and items:
            return {"next": "checkout", "changed": True}  # the bill, or their yes is lost
        # A model's reading alone isn't enough to undo something.
        plain = {"cancel": asks_to_cancel, "empty_cart": asks_to_empty}.get(intent)
        sure = plain is None or plain(message)
        return {"next": "manage", "request": {**update["request"], "intent": intent, "sure": sure}}
    if (
        intent in ("order", "edit", "menu")
        and not (asks_to_swap(message) and items)
        and (found := await _from_places(update, runtime, request, message, offer))
    ):
        return found
    taken = _taken(request, message, offer, last, may_add)
    of_the_cart = [i for i in items if (request.refers_to or "?").lower() in i["name"].lower()]
    if intent == "set_quantity" and of_the_cart and not _asks_too_much(offer):
        taken = None  # "make it 1 naan" is about the one in the cart, not on the list
    if taken and _asks_too_much(offer) and not request.agrees:
        taken = _fewer(request, taken, cart)
    specific = _is_specific(update["request"])
    if request.agrees and offer and not taken and not specific and not may_add:
        return _which_one(update, runtime, offer)
    # With something in the cart, "the same" means that, not their last order.
    if taken or request.repeat == "usual" or (request.repeat and not items):
        option = taken or await _earlier_order(tools, request)
        if not option:
            where = f" from {request.restaurant}" if request.restaurant else ""
            return ask(f"I can't find an earlier order of yours{where}. What would you like?")
        dishes = option["items"]
        if not taken and (out := closest(without_what(message), dishes)[0]):
            left = [dish for dish in dishes if dish not in out]  # "the usual without the rice"
            option, dishes = ({**option, "items": left}, left) if left else (option, dishes)
            gone = " ".join(dish["name"].lower() for dish in out)
            request.dishes = [dish for dish in request.dishes if dish.lower() not in gone]
        if not taken and (intent == "other" or asks_to_look(message)):  # "what's my usual?"
            question = f"That's {_with_places(dishes)}. Would you like it again?"
            return {**ask(question), "offer": {"options": [option]}}
        names = " ".join(dish["name"].lower() for dish in dishes)
        others = [dish for dish in request.dishes if dish.lower() not in names]
        if len(dishes) == 1 and not others and (request.quantity or 1) > 1:
            option = {**option, "items": [{**dishes[0], "quantity": request.quantity}]}
        rest = {**update["request"], "intent": "order", "dishes": others, "repeat": None}
        rest["add"] = not asks_to_look(message)  # "yes, and a coke" is for both
        # "My usual instead": what is in the cart now makes room for it. But after "there's no
        # pizza, you can have ...", "the first one instead" may only mean the pizza.
        named = [i for i in items if (request.refers_to or "?").lower() in i["name"].lower()]
        old = named if taken else _meant(items, request.refers_to)
        old = old if says_instead(message) else []
        room = [item["dish_id"] for item in old] or taken and offer.get("instead_of")
        order = {"options": [option], "instead_of": room or []}
        return {"next": "add", "offer": order, "request": rest}
    lifted = not specific and only_lifts_limits(message)
    # "My limit is 800 then", when their order was over it. "No limit" may be about a list.
    if items and (intent == "other" and request.max_total or lifted and not offer):
        return {"next": "checkout", "changed": True}
    if lifted:
        intent = "menu"
    if intent == "unclear":
        return ask(
            "Sorry, I didn't understand that. Which dish or cuisine would you like? "
            'You can also say "menu" to see what suits you.'
        )
    asked_for = update["request"]
    if intent == "order" and not _narrowed(request, message) and not (was_asked and may_add):
        order = None if items or was_asked else await _earlier_order(tools, request)
        question = order and _usual(order)
        before = " ".join(said["text"] for said in update.get("history", []))
        if order and question not in before and await _still_fits(tools, order, update):
            greeting = f"{_hello(update, runtime)} {question}, or something else?"
            seen = [*(update.get("shown") or []), *map(_kind_and_place, order["items"])]
            return {**ask(greeting.strip()), "offer": {"options": [order]}, "shown": seen}
        # One question, but with something to say yes to.
        return {"next": "menu", "request": asked_for | _view(asked_for, message, last)}
    if not may_add and _wants_new(request, message, cart):
        intent = "menu"  # they named food, but didn't ask for it to be added
    if request.restaurant and intent in ("order", "edit", "menu"):
        place = await _find_restaurant(tools, request.restaurant, update["allergens"])
        if (question := place.pop("question", None)) and not was_asked:
            return {**ask(question), "did_you_mean": True}
        if (which := place.pop("which", None)) and not request.dishes:
            return {**ask(f"Which one: {' or '.join(which)}?"), "places": which}
        asked_for = {**asked_for, **place}
    if intent == "menu":
        if asks_for_theirs(message) and not specific:  # "what else do they have?"
            asked_for = {**asked_for, **_place_in_mind(offer, last, items)}
        return {"next": "menu", "request": asked_for | _view(asked_for, message, last, lifted)}
    if intent == "checkout":
        return {"next": "checkout"}

    if intent in ("set_quantity", "edit"):
        if not items and not request.dishes and not was_asked:
            return ask("Your cart is empty, so there's nothing to change yet. What would you like?")
        if (gone := _not_there_to_change(request, message, items)) and not was_asked:
            have = (
                f"There's no {gone} in your cart, only {memory.and_([_the_one(i) for i in items])}."
            )
            return ask(f"{have} What would you like to change?")
        if request.unclear_reference and len(items) > 1 and not was_asked:
            return ask(f"Which one do you mean: {_which(items)}?")
    if intent == "set_quantity" and items and request.quantity is not None:
        wanted = (request.refers_to or next(iter(request.dishes), "")).lower()
        place = (request.restaurant or "").lower()
        matches = [
            item
            for item in items
            if (wanted or place)
            and wanted in item["name"].lower()
            and place in item["restaurant_name"].lower()
        ]
        if len(items) == 1 or len(matches) == 1:
            target = (matches or items)[0]["dish_id"]
            return {"next": "quantity", "request": {**update["request"], "refers_to": target}}
        if not was_asked:
            return ask(f"Which one: {_which(items)}?")
    return {"next": "look", "request": asked_for}


def _wants_new(request: Request, message: str, cart: dict) -> bool:
    """Whether this is about food that isn't in the cart yet. "Remove the naan, and what desserts
    are there?" is about the cart first."""
    if request.intent not in ("edit", "set_quantity"):
        return request.intent == "order"
    named = _not_in_cart(request.dishes, cart) or request.cuisine or request.spice
    return bool(named) and not asks_to_remove(message)


def _fewer(request: Request, option: dict, cart: dict) -> dict | None:
    """ "Just one then", as an answer to "make it 3 anyway?"."""
    [item, *more] = option["items"]
    if more or not request.quantity or request.quantity == item["quantity"]:
        return None  # it takes a yes, and "no vada please" names the dish as well
    if item["dish_id"] in {line["dish_id"] for line in cart["items"]}:
        return None  # a change like any other
    return {"items": [item | {"quantity": request.quantity}]}


def _place_in_mind(offer: dict | None, last: dict, in_cart: list[dict]) -> dict:
    """The one restaurant that we were just talking about, or that their dishes are from."""
    about = (offer or {}).get("about")
    options = [about] if about else (offer or {}).get("options", [])
    for dishes in ([dish for option in options for dish in option["items"]], in_cart):
        places = {dish["restaurant_id"]: dish["restaurant_name"] for dish in dishes}
        if len(places) == 1:
            [(restaurant_id, name)] = places.items()
            return {"restaurant_id": restaurant_id, "restaurant": name}
    return {key: last.get(key) for key in ("restaurant_id", "restaurant")}


def _view(request: dict, message: str, last: dict, lifted: bool = False) -> dict:
    """How to list what they want to see: how many, in which order, and whether only dishes that
    this chat hasn't shown yet."""
    before = last.get("sort") if is_more(message) else None
    view: dict[str, Any] = {"intent": "menu", "sort": sorted_by(message) or before}
    count = request["quantity"] or 1  # "Show me 5 desserts", but not the "for two" of before
    if count > 1 and count != last.get("quantity") and not says_for_how_many(message):
        view |= {"quantity": None, "show": count}
    tells = remembering.only_tells(message)  # "I love paneer": a few of those will do
    ours = leaves_it_to_us(message)
    ideas = asks_for_ideas(message) or request["wish"] == "suggest" or tells
    specific = _is_specific(request)
    limited = request["diet"] or request["max_total"] or request["max_eta_minutes"]
    # "I need some lunch" leaves it open, and "the menu" or "no limit" asks for all there is.
    all_of_it = lifted or is_more(message) or asks_for_everything(message)
    leaves_open_what = not (specific or limited or all_of_it)
    if ours and wants_one(message):
        view["show"] = 1
    elif ideas or ours or leaves_open_what:
        view.setdefault("show", MOST_SUGGESTED)
    if not specific and (tells or not limited):
        view["suggest"] = bool(ideas or ours or leaves_open_what)
    asks_again = ours or ideas and not tells  # another "suggest something" wants others
    others = request["wish"] == "more" or wants_others(message) or asks_again
    if sorted_by(message) and not wants_others(message):  # "cheaper" is about the same ones
        others = False
    if request.get("whole"):  # from the start, unless that is what they are looking at
        others, whole_again = bool(last.get("whole")), True
    else:
        whole_again = False
    if request["dishes"]:  # "more biryani", but not "a dosa aur an idli"
        others = others and request["dishes"] == last.get("dishes")
    whole = specific or limited or lifted or tells or goes_on(message) or whole_again
    view["new"] = bool(others or not whole)
    if occasion := request.get("occasion"):  # "breakfast ideas": a few, and others the next time
        view |= {"suggest": True, "show": view.get("show") or MOST_SUGGESTED}
        view["new"] = occasion == last.get("occasion")
    return view


def _narrowed(request: Request, message: str) -> bool:
    """Is there anything to choose by? The model sometimes says no although it noted a diet."""
    said = ("dishes", "cuisine", "restaurant", "spice", "diet", "max_total", "max_eta_minutes")
    if any(getattr(request, field) for field in said):
        return True
    return request.has_food_signal and not is_vague(message)


def _the_one(item: dict) -> str:
    return f"the {item['name']}"


def _not_there_to_change(request: Request, message: str, items: list[dict]) -> str | None:
    """ "Swap the paneer", when there is none in the cart. Then no other dish may go."""
    name = request.refers_to
    if not name or not (asks_to_swap(message) or asks_to_remove(message)):
        return None
    foods = memory.food_words(name) - {"desserts", "healthy", "chinese", "indian", "south", "north"}
    if not foods or not mentions(message, name) or closest(name, items)[0]:
        return None
    return name.lower()


async def _from_places(
    update: dict, runtime: Run, request: Request, message: str, offer: dict | None
) -> dict | None:
    """ "Butter chicken from Dosa Co and Chaat House": one from each. Models read only one
    restaurant. None if the message doesn't name dishes and several places, as then the usual way
    will do."""
    if not request.dishes or not _MAYBE_A_PLACE.search(message.lower()):
        return None
    tools, avoid = runtime.context.tools, update["allergens"]
    everywhere = await tools.call("search_restaurants", exclude_allergens=avoid, limit=30)
    nearby = {r["name"]: r["id"] for r in everywhere.data["restaurants"]}
    found = places.spots(message, list(nearby))
    if not found:
        return None
    asked, left = places.wishes(message, request.dishes, found)
    if not asked or len(found) == 1 and (left or not update["request"]["add"]):
        return None
    allergens = rules.parse_allergens(avoid)
    limits = {**update["limits"], "max_total": None}  # what it costs is asked about when it's added
    menus: dict[str, list[dict]] = {}
    for name in dict.fromkeys(name for wish in asked for name in wish.spot.names):
        menu = (await tools.call("get_menu", restaurant_id=nearby[name])).data
        fits = [dish for dish in menu["dishes"] if _suits(dish, allergens, limits)]
        menus[name] = _sold_by(menu["restaurant"], fits)
    shown_ids = [i["dish_id"] for o in (offer or {}).get("options", []) for i in o["items"]]
    dishes, missing = [], []
    options = (offer or {}).get("options", [])
    adds = update["request"]["add"]
    # "Add the first one, and a jeera rice from Chaat House"
    picked = [options[n]["items"][0] for n in numbers_said(message, len(options))] if adds else []
    for wish in asked:
        fits = [d for name in wish.spot.names for d in menus[name] if _is_called(d, wish.dish)]
        if not fits:
            where = " or ".join(wish.spot.names)
            missing.append(f"There's no {wish.dish} at {where} that suits you.")
            continue
        # The one that they saw on the list, or else the best rated
        best = min(fits, key=lambda d: (d["id"] not in shown_ids, -d["rating"], d["price"]))
        dishes.append((best, wish.quantity))
    if not dishes:
        return None
    rest = {**update["request"], "intent": "order", "dishes": left, "restaurant": None}
    if not update["request"]["add"]:
        now = update | {"request": {**rest, "quantity": None}}
        return _offer(now, runtime, " ".join(missing), "you can have:", [d for d, _ in dishes])
    lines = [*picked, *(shown.as_item(dish, count) for dish, count in dishes)]
    lines = list({line["dish_id"]: line for line in lines}.values())
    option = {"items": lines, "over_limit": False, "missing": missing}
    return {"next": "add", "offer": {"options": [option], "instead_of": []}, "request": rest}


# All of our restaurants are called something like this.
_MAYBE_A_PLACE = re.compile(
    r"\b(?:cafe|co|corner|darbar|express|hub|house|hous|junction|kitchen|point)\b"
)


async def _find_restaurant(tools: McpTools, name: str, allergens: list[str]) -> dict:
    """The restaurant the user named: its restaurant_id, a question ("did you mean"), or why it's
    not_there. Empty if several have that name."""
    everywhere = await tools.call("search_restaurants", exclude_allergens=allergens, limit=30)
    nearby = {r["name"].lower(): r for r in everywhere.data["restaurants"]}
    if exact := nearby.get(name.strip().lower()):
        return {"restaurant_id": exact["id"], "restaurant": exact["name"]}
    # "Dosa Co", for Dosa Co 25
    called = [r for r in nearby.values() if places.is_called(r["name"], name)]
    if len(called) > 1:
        return {"which": [r["name"] for r in called]}
    if called:
        return {"restaurant_id": called[0]["id"], "restaurant": called[0]["name"]}
    named = (await tools.call("search_restaurants", query=name)).data
    named["restaurants"] = [
        # "Dosa Co" also finds the dosas of a place that isn't called that.
        r
        for r in named["restaurants"]
        if name.strip().lower() in r["name"].lower()
    ] or named["restaurants"]
    if len(named["restaurants"]) == 1:  # "Chaat", if there is only one
        [only] = named["restaurants"]
        return {"restaurant_id": only["id"], "restaurant": only["name"]}
    if named["restaurants"]:
        return {}
    if named["reason"] != "unavailable":  # closed, or nothing there suits them
        return {"not_there": named["note"]}
    found = {"not_there": f"I can't find a restaurant called {name} near you."}
    if closest := difflib.get_close_matches(name.strip().lower(), nearby, n=1, cutoff=0.6):
        found["question"] = f"I couldn't find {name}. Did you mean {nearby[closest[0]]['name']}?"
    return found


# --- the model's turn ---


async def _not_there(state: State, runtime: Run) -> str | None:
    """Why the restaurant they named can't give them what they want, if it can't."""
    request = state["request"]
    dishes, spice = request["dishes"][:MOST_SEARCHES], request["spice"]
    place, name = request.get("restaurant_id"), request["restaurant"]
    if not place:
        return request.get("not_there")
    for query in dishes or [name]:
        search = {"query": query, "limit": 30, **SPICE_FILTERS.get(spice, {})}
        found = await _search(runtime.context.tools, state, search)
        if not found.data or any(r["id"] == place for r in found.data["restaurants"]):
            return None
    kind = "non-veg " if _only_nonveg(request) else ""
    wanted = f"{spice or ''} {kind}{' or '.join(dishes)}".strip()
    return f"There's no {wanted} at {name} that suits you." if dishes else found.message


async def look(state: State, runtime: Run) -> dict:
    """Do the obvious first searches in code, so that the model can pick a dish straight away."""
    request = state["request"]
    if why := await _not_there(state, runtime):  # say so, and show what they can have
        request = {**request, "restaurant_id": None, "not_there": why}
        return {"next": "menu", "request": request}

    searches = _first_look(request, state["cart"])
    if request["intent"] == "order" and not _is_specific(request):  # so go by what they like
        likes = [fact.value for fact in _tastes(state, runtime) if fact.kind == "likes"]
        liked = [("search_restaurants", {"query": food, "limit": 3}) for food in likes[-2:]]
        searches = [*liked, *searches]
    calls = [
        {"name": name, "args": args, "id": f"first-look-{number}"}
        for number, (name, args) in enumerate(searches)
    ]
    if not calls:
        return {"next": "agent", "start": state["cart"]}
    # The model sees these as calls of its own.
    first = {"scratch": [AIMessage("", tool_calls=calls)], "start": state["cart"]}
    if request["add"] and not leaves_open(state["heard"]):
        named = _not_in_cart(request["dishes"], state["cart"])
        first["wanted"] = {dish: [] for dish in named if mentions(state["heard"], dish)}
    return {**await call_tools(state | first, runtime), "start": state["cart"]}


def _tastes(state: State, runtime: Run) -> list[Fact]:
    return remembering.that_count(runtime.context.memories.facts, state["request"])


def _not_in_cart(dishes: list[str], cart: dict) -> list[str]:
    names = [item["name"].lower() for item in cart["items"]]
    return [dish for dish in dishes if not any(dish.lower() in name for name in names)]


def _first_look(request: dict, cart: dict) -> list[tuple[str, dict]]:
    """The menu and searches this message plainly needs: (tool, arguments) pairs."""
    if restaurant_id := request.get("restaurant_id"):
        return [("get_menu", {"restaurant_id": restaurant_id})]

    items, dishes = cart["items"], request["dishes"]
    if request["intent"] == "edit":  # what is in the cart is what they want to change
        dishes = _not_in_cart(dishes, cart)
    dishes = dishes[:MOST_SEARCHES]
    named = dishes or request["cuisine"] or request["restaurant"]
    if items and request["intent"] == "edit" and not named:  # "something milder instead"
        menus = _by_place(_meant(items, request["refers_to"])).values()
        places = [{"restaurant_id": menu[0]["restaurant_id"]} for menu in menus]
        return [("get_menu", place) for place in places[:MOST_SEARCHES]]

    spice = SPICE_FILTERS.get(request["spice"], {})
    if dishes:
        # A named dish decides on its own: a biryani counts wherever it is sold.
        searches = [{"query": dish, **spice} for dish in dishes]
    else:
        searches = [{"query": request["restaurant"], "cuisine": request["cuisine"], **spice}]
        if request["cuisine"] == "Healthy" and request["spice"] != "spicy":
            # That is also how the model reads "light", and two cities have no such restaurant.
            searches.append({**SPICE_FILTERS["mild"], "limit": 4})
    if request["intent"] == "order" or any(any(search.values()) for search in searches):
        return [("search_restaurants", search) for search in searches]
    return []


def _from_text(text: str, number: int) -> dict:
    """A tool call that the model wrote as text, or else its text as a reply."""
    if found := re.search(r"\{.*\}", text, re.DOTALL):
        try:
            args = json.loads(found[0])
        except ValueError:
            args = {}
        if isinstance(args.get("arguments"), dict):
            args = args["arguments"]
        if args.get("dish_id"):
            return {"name": "add_to_cart", "args": args, "id": f"reply-{number}"}
        text = str(args.get("text") or args.get("say") or text)
    return {"name": "reply", "args": {"text": text}, "id": f"reply-{number}"}


def _allowed_tools(state: State) -> list[str]:
    """A question is answered without touching the cart."""
    question = state["request"]["intent"] == "other"
    return [tool for tool in MODEL_TOOLS if not (question and tool == "add_to_cart")]


async def agent(state: State, runtime: Run) -> dict:
    """Ask the model what to do next. It answers only in tool calls."""
    rounds = state["rounds"] + 1
    tastes = remembering.for_the_model(_tastes(state, runtime))
    offer = state.get("offer")  # only if they ask about it
    system = prompts.ACT.format(
        request=json.dumps({k: v for k, v in state["request"].items() if v not in (None, [])}),
        cart=as_text(state["cart"]) if state["cart"]["items"] else "empty",
        limits=json.dumps(
            {k: v for k, v in state["limits"].items() if v} | {"allergies": state["allergens"]}
        ),
        language=prompts.LANGUAGES[state["request"]["language"]],
        shown=prompts.SHOWN.format(shown=shown.facts(offer["options"])) if offer else "",
        tastes=prompts.TASTES.format(tastes=json.dumps(tastes)) if tastes else "",
    )
    messages = [
        SystemMessage(system),
        *_past(state),
        HumanMessage(state["message"]),
        *state["scratch"],
    ]
    allowed = _allowed_tools(state)
    specs = [s for s in runtime.context.specs if s["function"]["name"] in ("reply", *allowed)]
    if rounds == MAX_ROUNDS:  # the last round is for a reply
        specs = [REPLY]
    try:
        answer, used = await runtime.context.model.act(messages, specs)
    except AllModelsBusy:
        if instead := _without_a_model(state, runtime):
            return instead
        raise
    if not answer.tool_calls:  # plain text after all
        answer = AIMessage("", tool_calls=[_from_text(str(answer.text), rounds)])
    return {
        "scratch": [*state["scratch"], answer],
        "rounds": rounds,
        "usage": add_usage(state["usage"], used),
        "next": "tools",
    }


def _without_a_model(state: State, runtime: Run) -> dict | None:
    """What code can still do if no model answers: show the dishes, for them to choose from, or say
    what was done before the models went quiet."""
    if state["changed"] and state.get("start"):
        said = claims.what_changed(state["start"], state["cart"])
        return {"reply": _say(state, runtime, said), "next": "checkout"}
    request = state["request"]
    says_what = _is_specific(request) or request["max_total"] or request["max_eta_minutes"]
    if request["intent"] == "order" and says_what and not state.get("offer"):
        view = {"intent": "menu", "show": None, "suggest": False, "new": False}
        return {"request": {**request, **view}, "next": "menu"}
    return None


# --- what they want to spend ---


def _price_limit(limits: dict) -> int | None:
    """What to send along with the cart. The server keeps the last limit it was given, also from
    another assistant. So one the user takes back is replaced by the highest there is."""
    if "max_total" in limits:
        return limits["max_total"] or MAX_RUPEES
    return None


def _limit(cart: dict, limits: dict) -> int | None:
    """What this order may cost without asking them: their budget, or the limit for this order,
    which they may have given to the web app."""
    held = cart["limits"]
    return rules.order_limit(_price_limit(limits) or held["max_total"], held["default_budget"])


def _is_over(cart: dict, limits: dict) -> bool:
    """Whether the order costs more than the limit they gave for it."""
    given = _price_limit(limits) or cart["limits"]["max_total"]
    return given is not None and cart["total"] > given


def _too_much(state: State, items: list[dict], instead_of: Iterable[str] = ()) -> int | None:
    """What the order would cost with these dishes, if that's more than they want to spend."""
    cart, limit = state["cart"], _limit(state["cart"], state.get("limits", {}))
    # The later one counts, if a dish is in both
    costs = {i["dish_id"]: i["price"] * i["quantity"] for i in [*cart["items"], *items]}
    total = sum(cost for dish_id, cost in costs.items() if dish_id not in instead_of)
    return total if limit is not None and total > max(limit, cart["total"]) else None


def _whose_limit(state: State) -> str:
    """Whether it's the limit for this order that counts, or the budget in their profile."""
    cart, limits = state["cart"], state.get("limits", {})
    given = _price_limit(limits) or cart["limits"]["max_total"]
    return "limit" if given == _limit(cart, limits) else "budget"


def _ask_first(
    state: State,
    runtime: Run,
    option: dict,
    total: int,
    instead_of: Iterable[str] = (),
    then: dict | None = None,
) -> dict:
    """Nothing that takes their order over the limit goes in before they say yes to the amount.
    `then` is what else they asked for, to go on with after a yes."""
    limit = _limit(state["cart"], state.get("limits", {}))
    has = {item["dish_id"]: item["name"] for item in state["cart"]["items"]}
    [first, *more] = option["items"]
    what, go_on = _the(option["items"]), "Add them" if more or first["quantity"] > 1 else "Add it"
    if old := [has[dish_id] for dish_id in instead_of if dish_id in has]:
        what, go_on = f"{what} instead of the {memory.and_(old)}", "Swap"
    elif first["dish_id"] in has and not more:
        go_on = f"Make it {first['quantity']}"
    question = (
        f"With {what}, your order would be Rs {total}, over your {_whose_limit(state)} of "
        f"Rs {limit}. {go_on} anyway?"
    )
    option = {**option, "asked_first": total, "question": question}
    return {
        "offer": {"options": [option], "instead_of": list(instead_of), "then": then},
        "asked": True,
        "reply": _say(state, runtime, question),
        "next": "finish",
    }


def _what_is_left(state: State) -> dict:
    """The limits for one more dish: what is in the cart has used up a part of the money. A dish
    that takes the place of another doesn't come on top of it."""
    limits, cart, request = state["limits"], state["cart"], state["request"]
    if not limits.get("diet") and request.get("diet") in ("veg", "jain"):
        limits = limits | {"diet": request["diet"]}  # only for what they ask now
    total = limits.get("max_total")
    makes_room = asks_to_swap(state["heard"]) or asks_to_remove(state["heard"])
    if not total or makes_room:
        return limits
    # "Make it two plates" isn't on top of the one that is in there.
    named = [name.lower() for name in request.get("dishes") or []]
    again = [i for i in cart["items"] if any(name in i["name"].lower() for name in named)]
    spent = cart["total"] - sum(item["price"] * item["quantity"] for item in again)
    return limits | {"max_total": max(total - spent, 1)}


def _limits_said(state: State) -> str:
    said, limits = [], state["limits"]
    if total := limits.get("max_total"):
        left = _what_is_left(state)["max_total"]
        whole = f"under Rs {total}"
        said.append(whole if left == total else f"for the Rs {left} left of your Rs {total} limit")
    if minutes := limits.get("max_eta_minutes"):
        said.append(f"within {minutes} minutes")
    return " and ".join(said)


def _within(state: State, heading: str) -> str:
    """Limits from earlier in the chat still count, so a list says which: "Under Rs 300, ..."."""
    return f"{said}, {heading}" if (said := _limits_said(state)) else heading


def _suits(dish: dict, avoid: rules.AllergenSet, limits: dict) -> bool:
    """What the chat asked for, on top of what the server already enforced."""
    if rules.allergen_hits(avoid, dish["name"], dish["allergens"]):
        return False
    if not _diet_allows(limits.get("diet"), dish):
        return False
    if dish["price"] > (limits.get("max_total") or dish["price"]):
        return False
    longest = limits.get("max_eta_minutes")
    return not (longest and dish["eta_minutes"] and dish["eta_minutes"] > longest)


def _kind_and_place(dish: dict) -> list[str]:
    return [rules.dish_kind(dish["name"]), dish["restaurant_id"]]


def _same_again(
    state: State, runtime: Run, notes: str, options: list[dict], ending: str, sort: str | None
) -> dict:
    """The list would be the one that's just above. So say that, and don't repeat it."""
    offer = state["offered"]["offer"]
    text = "You can still have one of those above." if notes else "Those are the dishes above."
    if '"show more"' in ending:
        text += f" {ending}"
    if len(options) > 1 and sorted_by(state["heard"]):
        [first] = options[0]["items"]
        same = [
            each for each in offer["options"] if each["items"][0]["dish_id"] == first["dish_id"]
        ]
        offer = {**offer, "about": same[0]}  # so "add it" means that one
        text = f"Nothing is faster than those above. The first is {_the([first])}"
        text += f", in about {options[0]['eta_minutes']} minutes."
        if sort == "price":
            text = f"Nothing is cheaper than those above. The lowest price is Rs {first['price']}, "
            text += f"for {_the([first])}."
    ask = "Which one would you like?" if len(options) > 1 else "Would you like it?"
    reply = _say(state, runtime, " ".join([notes, text, ask]).strip())
    return {"offer": offer, "asked": True, "reply": reply, "next": "finish"}


def _offer(
    state: State,
    runtime: Run,
    notes: str,
    heading: str,
    dishes: list[dict],
    ending: str = "",
    sort: str | None = None,
) -> dict:
    """Show dishes with their prices to choose from. Code writes the list, so it's always exact.
    Taking one only puts it in the cart: the order still needs its own yes.

    The web app gets the same dishes as data, just before the text, and what they are sorted by."""
    quantity = max(state["request"].get("quantity") or 1, 1)
    options = [shown.option(dish, quantity) for dish in dishes]
    # To send along when one is added, so that what they said in the chat counts there too
    said = {
        "quantity": quantity,
        "exclude_allergens": state["allergens"],
        "max_total": _price_limit(state["limits"]),
    }
    before = state["offered"]["offer"] or {}
    if said == before.get("said") and shown.are_the_same(options, before["options"]):
        return _same_again(state, runtime, notes, options, ending, sort)

    heading = f"{notes} {heading[0].upper()}{heading[1:]}".strip()
    lines = [heading]
    for number, dish in enumerate(dishes, 1):
        name = f"{quantity} x {dish['name']}" if quantity > 1 else dish["name"]
        place = "" if dish["restaurant_name"] in heading else f" from {dish['restaurant_name']}"
        cost = f"Rs {dish['price'] * quantity}, about {dish['eta_minutes']} minutes"
        lines.append(f"{number}. {name}{place}: {cost}")
    runtime.context.emit(
        {
            "type": "dishes",
            "heading": heading,
            "ending": ending,
            "dishes": [
                {key: dish[key] for key in ON_A_CARD}
                | {"over_limit": dish.get("over_limit", False)}
                for dish in dishes
            ],
            "sort": sort,
            **said,
        }
    )
    lines += [ending] if ending else []
    lines.append("Which one would you like?" if len(options) > 1 else "Would you like it?")
    listed = [*(state.get("shown") or []), *map(_kind_and_place, dishes)]
    return {
        "offer": {"options": options, "said": said},
        "shown": listed[-MOST_REMEMBERED:],
        "asked": True,
        "reply": _say(state, runtime, "\n".join(lines)),
        "next": "finish",
    }


def _instead(state: State, runtime: Run, nothing: list[ToolResult]) -> dict:
    """Nothing fits: say why, and offer dishes that do. Never just "not available"."""
    request, reasons = state["request"], [result.message for result in nothing]
    if not_there := request.get("not_there"):
        reasons = [not_there, *(reasons if request["dishes"] else [])]
    why, found = " ".join(dict.fromkeys(reasons)), nothing[0].data
    why = re.sub(r"^There's no\b", "Sorry, there's no", why)
    dishes = found["instead"]
    if state["cart"]["items"]:
        # They may want something to go with it. Never turn to the cart: they asked for food.
        dishes = [dish for dish in dishes if dish["similar"]] or dishes
        in_cart = {item["dish_id"] for item in state["cart"]["items"]}
        dishes = [dish for dish in dishes if dish["id"] not in in_cart] or dishes
    dishes = remembering.without_disliked(_tastes(state, runtime), dishes)
    if not dishes:  # not even over their limits: every restaurant is closed
        return {"reply": _say(state, runtime, why), "next": "finish"}
    if dishes[0]["over_limit"]:  # then they all are
        if asked := _named_but_too_much(state, runtime, dishes[0]):
            return asked
        dishes = [dish for dish in dishes if dish["similar"]] or dishes
        heading = "these come closest, but they're all over your limit:"
    else:
        kinds = {kind for kind, _ in state.get("shown") or []}
        others = [d for d in dishes if d["similar"] or rules.dish_kind(d["name"]) not in kinds]
        dishes = others if len(others) > 1 else dishes
        if alike := [dish for dish in dishes if dish["similar"]]:
            dishes = alike  # no curry for someone who asked for a sweet
        sweets = all(dish["cuisine"] == "Desserts" for dish in dishes)
        other = "some sweets" if alike and sweets else "other options"
        heading = f"I have {other} you might like:"
        if found["reason"] != "limits":  # which has named them already
            heading = _within(state, heading)
    most = min(request.get("show") or MOST_SUGGESTED, MOST_SUGGESTED)
    return _offer(state, runtime, why, heading, dishes[:most])


def _named_but_too_much(state: State, runtime: Run, dish: dict) -> dict | None:
    """ "Add a medu vada", when only the limit they gave earlier is in the way: ask about that one,
    and don't make them choose from a list first."""
    request, option = state["request"], shown.option(dish, state["request"]["quantity"] or 1)
    plainly = request.get("add") and len(request["dishes"]) == 1 and not request["refers_to"]
    if not plainly or request["max_total"] or not _is_called(dish, request["dishes"][0]):
        return None
    total = _too_much(state, option["items"])
    return _ask_first(state, runtime, option, total) if total else None


async def _search(tools: McpTools, state: State, args: dict) -> ToolResult:
    """Search with the limits from the chat attached."""
    limits, whole = _what_is_left(state), state["limits"].get("max_total")
    args = {"limit": 8, **args, "exclude_allergens": state["allergens"]}
    if diet := limits.get("diet"):
        args[f"{diet}_only"] = True
    if longest := limits.get("max_eta_minutes"):
        args["max_eta_minutes"] = longest
    quantity = max(state["request"].get("quantity") or 1, 1)
    if left := limits.get("max_total"):
        args["max_price"] = max(left // quantity, 1)
    searches = [args]
    if state["request"].get("diet") == "nonveg":
        # The tool has no setting for this, but the server knows the word.
        nonveg = {**args, "query": f"non-veg {args.get('query') or ''}".strip()}
        searches = [nonveg] if _only_nonveg(state["request"]) else [nonveg, args]
    for search in searches:
        result = await tools.call("search_restaurants", **search)
        if not result.ok or result.data["restaurants"]:
            return result
    why, ordered = result.data["note"], state["cart"]["total"]
    if left and quantity > 1:  # the server only knows the price of one
        why = why.replace(f"under Rs {args['max_price']}", f"under Rs {left} for {quantity}")
    if left != whole and "under Rs" in why:  # the cart has used up the rest of it
        used_up = f"Your order is Rs {ordered} already, and your limit is Rs {whole}."
        why = (
            used_up if ordered >= whole else f"{why} That's what is left of your Rs {whole} limit."
        )
    return ToolResult(result.data, code="NOTHING_FITS", message=why)


def _none_found(scratch: list[BaseMessage]) -> bool:
    """Whether every search of this turn came back empty."""
    searches = [m for m in scratch if m.type == "tool" and m.name == "search_restaurants"]
    return bool(searches) and all(m.content.startswith("NOTHING_FITS") for m in searches)


def _shown(dishes: list[str], seen: dict[str, dict]) -> bool:
    """Whether a dish they named is among the ones we found. If they named none, any may do."""
    if not dishes:
        return bool(seen)
    names = [dish["name"].lower() for dish in seen.values()]
    return any(dish.lower() in name for dish in dishes for name in names)


def _found(wanted: dict[str, list[str]], args: dict, result: ToolResult) -> dict[str, list[str]]:
    """Note what a search or menu has for each dish they named. Nothing if the model tried to add
    one and wasn't allowed to: then it only has to say why."""
    found, refused = _dishes_in(result), None if result.ok else args.get("dish_id")
    noted = {}
    for dish, ids in wanted.items():
        exact = args.get("query") == dish
        same = [i for i in found if exact or dish.lower() in found[i]["name"].lower()]
        noted[dish] = [] if refused in ids else same or ids
    return noted


def _forgotten(wanted: dict[str, list[str]], cart: dict, said: str) -> dict[str, list[str]]:
    """The dishes they named that the model could have added, or that we didn't find and it says
    nothing about. Some models add only one dish at a time, and leave it at that."""
    in_cart = {item["dish_id"] for item in cart["items"]}
    left = {dish: wanted[dish] for dish in _not_in_cart(list(wanted), cart)}
    return {
        dish: ids
        for dish, ids in left.items()
        if not in_cart & set(ids) and (ids or not mentions(said, dish.split()[-1]))
    }


def _dishes_in(result: ToolResult) -> dict[str, dict]:
    """The dishes that a search or a menu showed, by id, the way the cart has them."""
    data = result.data or {}
    found = [
        d for hit in data.get("restaurants", []) for d in _sold_by(hit, hit["matching_dishes"])
    ]
    if "restaurant" in data:
        found += _sold_by(data["restaurant"], data["dishes"])
    return {d["id"]: shown.as_item(d, 1) | {"allergens": d["allergens"]} for d in found}


def _to_their_taste(state: State, runtime: Run, places: list[dict]) -> list[dict]:
    """Search results without the dishes they said they don't like, if that leaves any."""
    facts = _tastes(state, runtime)
    left = [
        place | {"matching_dishes": dishes}
        for place in places
        if (dishes := [d for d in place["matching_dishes"] if remembering.liking(facts, d) >= 0])
    ]
    return left or places


async def _model_call(state: State, runtime: Run, name: str, args: dict) -> ToolResult:
    """Run one tool the model asked for, with the chat's limits attached by code."""
    tools = runtime.context.tools
    limits, allergens = state["limits"], state["allergens"]
    if name not in _allowed_tools(state):
        return ToolResult(code="NOT_ALLOWED", message=f"You can't call {name}. Use reply.")

    if name == "search_restaurants":
        result = await _search(tools, state, args)
        if result.ok:  # first the places they already order from: one delivery is nicer than two
            in_cart = {item["restaurant_id"] for item in state["cart"]["items"]}
            places = _to_their_taste(state, runtime, result.data["restaurants"])
            places.sort(key=lambda place: place["id"] not in in_cart)
            result.data["restaurants"] = places
        return result

    if name == "get_menu":
        result = await tools.call(name, **args)
        if result.ok:
            avoid, limits = rules.parse_allergens(allergens), _what_is_left(state)
            dishes, everything = result.data["dishes"], not _only_nonveg(state["request"])
            result.data["dishes"] = [
                d
                for d in dishes
                if _suits(d, avoid, limits) and (everything or d["veg_type"] == "nonveg")
            ]
            result.data["hidden_count"] += len(dishes) - len(result.data["dishes"])
        return result

    if name == "add_to_cart":
        args["exclude_allergens"] = allergens
        args["max_total"], args["hold_to_limit"] = _price_limit(limits), True
        dish_id = str(args.get("dish_id", "")).upper()
        in_cart = {i["dish_id"] for i in state["cart"]["items"]}
        removing = args.get("mode") == "set" and args.get("quantity") == 0
        if not state["request"].get("add") and not removing and dish_id not in in_cart:
            return ToolResult(
                code="NOT_ASKED",
                message="The user hasn't asked for this dish. Suggest it with reply instead.",
            )
        diet = _what_is_left(state).get("diet") or (
            "nonveg" if _only_nonveg(state["request"]) else None
        )
        if diet and not removing and dish_id not in {*state["seen"], *in_cart}:
            return ToolResult(
                code="DIET_BLOCKED",
                message=f"The user asked for {rules.DIET_NAMES[diet]} food. Add a dish from your "
                "search results.",
            )
    return await tools.call(name, **args)


def _check_reply(
    words: str, language: str, changed: bool, should_add: bool, known: list[dict]
) -> ToolResult:
    """Whether the user may see this reply. If not, the model is told why and tries again.
    `known`: the dishes that it can be about."""
    if claims.is_code(words):
        return ToolResult(
            code="NOT_WORDS",
            message="Don't write code or ids. Call the tool, or reply in plain words.",
        )
    if claims.says_it_ordered(words):
        return ToolResult(
            code="NOT_ORDERED",
            message="Nothing has been ordered, and you can't order. Reply without saying so.",
        )
    if labels.is_wrong(words, known):
        return ToolResult(
            code="ON_THE_LABEL",
            message="That allergen is on the dish's label. Look at `allergens` and reply again.",
        )
    if claims_a_change(words) and not changed:
        return ToolResult(
            code="NOTHING_CHANGED",
            message="You haven't changed the cart, so don't say you have. Call add_to_cart if the "
            "user asked for this dish, or reply differently.",
        )
    if not is_ours(words, language, or_english=True):
        return ToolResult(
            code="WRONG_LANGUAGE",
            message=f"Reply again, in {prompts.LANGUAGES[language]}. Use no other language.",
        )
    if should_add:
        return ToolResult(
            code="NOT_ADDED",
            message="If one of these dishes fits what they asked for, don't ask whether to add "
            "it: call add_to_cart. The app then asks for their yes. If none fits, send this reply "
            "again.",
        )
    return ToolResult(data={})


async def call_tools(state: State, runtime: Run) -> dict:
    """Run the model's tool calls. The turn moves on once it has replied and all of them worked."""
    scratch = list(state["scratch"])
    seen, wanted = dict(state["seen"]), state["wanted"]
    cart, tastes = state["cart"], _tastes(state, runtime)
    changed = state["changed"]
    nothing: list[ToolResult] = []  # searches that found nothing
    too_much: list[tuple[dict, str | None]] = []  # dishes over their limit, and what for
    # They asked for food, so choose. Only said once, in case the model has a reason not to.
    should_add = state["request"]["intent"] == "order" and state["rounds"] == 1
    # The same goes for a dish that is too much for them.
    told = any("LIMIT_EXCEEDED" in str(m.content) for m in scratch if m.type == "tool")
    update: dict[str, Any] = {"next": "agent"}
    replies: list[str] = []
    language = state["request"]["language"]
    finished = True
    for call in scratch[-1].tool_calls:
        name, args = call["name"], dict(call["args"])
        words = str(args.pop("text" if name == "reply" else "say", None) or "").strip()
        if name == "reply":
            result = _check_reply(
                words,
                language,
                changed,
                should_add and bool(seen) and not changed,
                _all_known(state, cart, seen),
            )
        else:
            now = state | {"cart": cart, "seen": seen}
            result = await _model_call(now, runtime, name, args)
            if result.ok and name == "get_menu":
                dishes = result.data["dishes"]
                result.data["dishes"] = remembering.without_disliked(tastes, dishes)
            seen |= _dishes_in(result)
            wanted = _found(wanted, args, result)
            if result.code == "LIMIT_EXCEEDED" and (line := _refused_line(args, seen, cart)):
                left = (_limit(cart, state["limits"]) or 0) - cart["total"]
                if not told and _has_cheaper(state["request"], seen, cart, line, left):
                    result.message += f" So choose one for at most Rs {left} in all."
                else:
                    too_much.append((line, args.get("replace_dish_id")))
        if result.ok and name == "add_to_cart":
            cart = result.data
            changed = True
            runtime.context.emit({"type": "cart"})
            if words and not is_ours(words, language, or_english=True):
                words = claims.what_changed(state["cart"], cart)
        if result.code == "NOTHING_FITS":
            nothing.append(result)

        if result.ok and name in ("reply", "add_to_cart"):
            replies += [words] if words and words not in replies else []
        else:
            finished = False
        scratch.append(ToolMessage(content=result.for_model(), tool_call_id=call["id"], name=name))

    if too_much:
        lines, instead_of = [line for line, _ in too_much], [old for _, old in too_much if old]
        now = state | {"cart": cart}
        if total := _too_much(now, lines, instead_of):
            if changed:  # in our own words: the model's may be about these dishes too
                now["reply"] = _say(state, runtime, claims.what_changed(state["start"], cart))
            others = [
                name
                for name in _forgotten(wanted, cart, "")
                if not any(_is_called(line, name) for line in lines)
            ]
            then = {**state["request"], "dishes": others} if others else None
            question = _ask_first(now, runtime, {"items": lines}, total, instead_of, then)
            return {"scratch": scratch, "cart": cart, "changed": changed, **question}

    # It got its second chance.
    again = sum("WRONG_LANGUAGE" in str(m.content) for m in scratch if m.type == "tool") > 1
    # Our own first look covers every restaurant, so then nothing fits for sure. Later on, the model
    # may have searched for something else although the menu it was given has what they want.
    request, first = state["request"], state["rounds"] == 0
    sure = first or not _shown(request["dishes"], seen)
    # "Remove the naan and add a pizza": without a pizza, there is still the naan to remove.
    half = first and request["intent"] == "edit" and request["refers_to"]
    if nothing and sure and not half and _none_found(scratch) and not changed:
        update |= _instead(state, runtime, nothing)
    if update["next"] == "agent":
        if finished and replies:
            if changed:
                cart, more = await _as_they_said(state, runtime, cart)
                now = state | {"cart": cart}
                said = " ".join(replies)
                same = cart["items"] == (state.get("start") or cart)["items"]
                if same and state["reply"] and claims_a_change(said):
                    replies = more  # we have said what was added before the model came in
                else:
                    replies = [_true_words(now, said, seen, bool(more)), *more]
            reply = _say(state, runtime, " ".join(replies)) if replies else state["reply"]
            update |= {"reply": reply, "next": "checkout"}
            if offer := state.get("offer"):  # they asked about the dishes we showed
                update |= _still_open(state | update, runtime, offer, bool(seen))
            left = _forgotten(wanted, cart, " ".join(reply))
            # Only if it did a part. The next time, `wanted` is what was left, so it's asked again
            # only if it then did a part of that.
            part = len(left) < len(wanted) or bool(state["reply"]) and changed
            told_so = any("LEFT_OUT" in str(m.content) for m in scratch if m.type == "tool")
            if (
                left
                and part
                and (len(left) < len(wanted) or not told_so)
                and (state["rounds"] < MAX_ROUNDS)
            ):
                wanted, update["next"] = left, "agent"
                scratch[-1].content += (
                    f"\nLEFT_OUT: The user also named {' and '.join(left)}. Add it now, or say why "
                    "not. They have read your reply, so don't repeat it."
                )
        elif state["rounds"] >= MAX_ROUNDS or again:
            sorry = "Sorry, I couldn't work that out. Could you put it another way?"
            update |= {"reply": _say(state, runtime, sorry), "next": "checkout"}
    return {
        "scratch": scratch,
        "seen": seen,
        "wanted": wanted,
        "cart": cart,
        "changed": changed,
        **update,
    }


def _all_known(state: State, cart: dict, seen: dict[str, dict]) -> list[dict]:
    """The dishes a reply can be about, each with its label."""
    offer = state.get("offer") or {}
    listed = [
        item | {"allergens": option["allergens"]}
        for option in offer.get("options", [])
        for item in option["items"]
        if "allergens" in option
    ]
    return [*seen.values(), *listed, *cart["items"]]


async def _as_they_said(state: State, runtime: Run, cart: dict) -> tuple[dict, list[str]]:
    """Models forget one of two changes. So those that the message plainly asked for are made
    now. Returns the cart, and what went wrong."""
    notes: list[str] = []
    has = {line["dish_id"]: line["quantity"] for line in cart["items"]}
    for dish_id, count in (state.get("counts") or {}).items():
        if has.get(dish_id, count) == count:  # right, or swapped for another
            continue
        result = await runtime.context.tools.call(
            "add_to_cart",
            dish_id=dish_id,
            quantity=count,
            mode="set",
            exclude_allergens=state["allergens"],
            max_total=_price_limit(state["limits"]),
            hold_to_limit=True,
        )
        if result.ok:
            cart = result.data
            runtime.context.emit({"type": "cart"})
        else:
            notes.append(result.message)
    return cart, notes


def _true_words(state: State, words: str, seen: dict[str, dict], failed: bool) -> str:
    """The model's words about a change, or our own if they don't go with the cart."""
    before, after = state.get("start") or state["cart"], state["cart"]
    known = _all_known(state, before, seen)
    known += [line for line in after["items"] if line["dish_id"] not in seen]
    wrong = (
        failed
        or claims.is_code(words)
        or claims.says_it_ordered(words)
        or claims.is_wrong(words, before, after, known)
        or labels.is_wrong(words, known)
    )
    return claims.what_changed(before, after) if wrong else words


def _refused_line(args: dict, seen: dict[str, dict], cart: dict) -> dict | None:
    """The line that the cart would have had, if it hadn't been too much."""
    lines = {line["dish_id"]: line for line in cart["items"]}
    dish_id, old = (str(args.get(k) or "").upper() for k in ("dish_id", "replace_dish_id"))
    if not (dish := lines.get(dish_id) or seen.get(dish_id)):
        return None
    count = args.get("quantity") or lines.get(old, {}).get("quantity") or 1
    if args.get("mode") != "set" and dish_id in lines:
        count += lines[dish_id]["quantity"]
    return shown.as_line(dish, count)


def _has_cheaper(request: dict, seen: dict[str, dict], cart: dict, line: dict, left: int) -> bool:
    """Whether the model could have chosen one that fits: another biryani, if they said no more
    than "biryani", or any dish if they left it open."""
    if line["dish_id"] in {item["dish_id"] for item in cart["items"]}:
        return False
    named = [name for name in request["dishes"] if _is_called(line, name)]
    if request["dishes"] and not named:
        return False
    return any(
        dish["price"] * line["quantity"] <= left
        for dish in seen.values()
        if not named or any(_is_called(dish, name) for name in named)
    )


def _still_open(state: State, runtime: Run, offer: dict, searched: bool) -> dict:
    """The dishes they can still take after our answer, and which one it was about. None if the
    model looked for other dishes: then a yes may be to one of those."""
    if searched:
        return {"offer": None}
    options, reply = offer["options"], state["reply"]
    about = shown.talked_about(state["heard"], reply[-1], offer)
    if len(options) == 1 and "?" not in reply[-1]:  # a yes must answer what we said last
        reply = _say(state, runtime, _would_you_like(options[0]))
    return {"offer": {**offer, "about": about}, "reply": reply}


# --- steps that are code only ---


async def set_quantity(state: State, runtime: Run) -> dict:
    """One dish, or each that `counts` has. All of them or none, if it takes a yes."""
    request, cart = state["request"], state["cart"]
    counts = request.get("counts") or {request["refers_to"]: max(request["quantity"], 0)}
    in_cart = {item["dish_id"]: item for item in cart["items"]}
    counts = {dish_id: count for dish_id, count in counts.items() if dish_id in in_cart}
    lines = [shown.as_line(in_cart[dish_id], count) for dish_id, count in counts.items()]
    gone = [line["dish_id"] for line in lines if not line["quantity"]]
    left = [line for line in lines if line["quantity"]]
    if left and (total := _too_much(state, left, gone)):
        return _ask_first(state, runtime, {"items": left}, total, gone)
    limits, notes = state.get("limits", {}), []
    for dish_id, count in sorted(counts.items(), key=lambda each: each[1]):  # first what goes
        result = await runtime.context.tools.call(
            "add_to_cart",
            dish_id=dish_id,
            quantity=count,
            mode="set",
            exclude_allergens=state.get("allergens", []),
            max_total=_price_limit(limits),
        )
        if result.ok:
            cart = result.data
        else:
            notes.append(result.message)
    runtime.context.emit({"type": "cart"})
    if len(notes) == len(counts):
        return {"reply": _say(state, runtime, " ".join(notes)), "next": "finish"}
    if not cart["items"]:
        text = "Your cart is empty now. What would you like?"
        return {"cart": cart, "asked": True, "reply": _say(state, runtime, text), "next": "finish"}
    said = " ".join([claims.what_changed(state["cart"], cart), *notes])
    return {
        "cart": cart,
        "changed": True,
        "reply": _say(state, runtime, said),
        "next": "checkout",
    }


def _sold_by(restaurant: dict, dishes: list[dict]) -> list[dict]:
    place = {f"restaurant_{key}": restaurant[key] for key in ("id", "name", "cuisine")}
    return [{**dish, **place} for dish in dishes]


def _is_called(dish: dict, name: str) -> bool:
    """Whether it is the dish they named, or a version of it."""
    joined = dish["name"].lower().replace(" ", "")
    return all(word.rstrip("s") in joined for word in name.lower().split())


def _best_first(
    dishes: list[dict],
    request: dict,
    tastes: list[Fact],
    habits: tuple[str, ...] = (),
    suits: tuple[Occasion, ...] = (),
) -> list[dict]:
    """What they like first, then what they often order, what suits the moment and then the best
    rated. Or the cheapest or fastest, if they said so.

    One of each kind is enough, so that "(Large)" and "(Regular)" don't fill the list. But a dish
    they named is listed for every restaurant that has it: first the different kinds of biryani,
    then the same ones from elsewhere."""
    sort = request.get("sort")

    def rank(dish: dict) -> tuple:
        fits = moment.how_well(dish["name"], suits) if suits else 0
        # Nobody means that by "dinner"
        sweet = dish["restaurant_cuisine"] == "Desserts" and not fits
        first = -dish["rating"] if sort == "rating" else dish[sort] if sort else sweet
        habit = rules.dish_kind(dish["name"]) in habits
        return (first, -remembering.liking(tastes, dish), not habit, -fits, -dish["rating"])

    def key(dish: dict) -> tuple:
        kind, place = _kind_and_place(dish)
        return (kind, place) if request["dishes"] else (kind,)

    best: dict[tuple, dict] = {}
    for dish in sorted(dishes, key=rank):
        best.setdefault(key(dish), dish)
    listed = list(best.values())
    if sort:
        return listed
    kinds = [rules.dish_kind(dish["name"]) for dish in listed]
    turn = [kinds[:i].count(kind) for i, kind in enumerate(kinds)]
    return [listed[i] for i in sorted(range(len(listed)), key=turn.__getitem__)]


def _is_one_dish(dishes: Iterable[dict]) -> bool:
    """The same dish, from several places: something to compare."""
    known = [(rules.dish_kind(dish["name"]), dish["restaurant_id"]) for dish in dishes]
    kinds, places = {kind for kind, _ in known}, {place for _, place in known}
    return len(kinds) == 1 and len(places) > 1


async def _all_there_is(
    state: State, runtime: Run, request: dict
) -> tuple[dict[str | None, list[dict]], list[ToolResult]]:
    """What all restaurants have of each dish they named, and why there is nothing of the others."""
    found, nothing = {}, []
    searches = _first_look({**request, "restaurant_id": None, "intent": "order"}, {"items": []})
    for _, search in searches:
        result = await _search(runtime.context.tools, state, {**search, "limit": 30})
        if result.code == "NOTHING_FITS":
            nothing.append(result)
            continue
        hits = _to_their_taste(state, runtime, result.data["restaurants"])
        dishes = [dish for hit in hits for dish in _sold_by(hit, hit["matching_dishes"])]
        if not request["dishes"]:
            return {None: dishes}, nothing  # the next search is for when this one finds nothing
        # "Biryani" also finds whatever else a biryani restaurant sells.
        name = search["query"]
        found[name] = [dish for dish in dishes if _is_called(dish, name)] or dishes
    return found, nothing


def _occasions(request: dict, runtime: Run) -> tuple[tuple[Occasion, ...], str]:
    """What the dishes should suit, if they left the choice open or asked for that, and what to say
    first if they asked about the weather and there is nothing to go by."""
    now, asked = runtime.context.moment, request.get("occasion")
    if not now or not request.get("suggest") or request.get("sort"):
        return (), ""
    if asked == occasions.WEATHER and now.weather is None:
        return now.occasions, "I can't tell the weather right now."
    if asked == occasions.WEATHER and now.weather == "mild":
        return now.occasions, f"It's neither rainy, hot nor cold in {now.city} right now."
    if asked in (None, occasions.NOW, occasions.WEATHER):
        return now.occasions, ""
    return (asked,), ""


def _suitable(dishes: list[dict], occasion: Occasion, tastes: list[Fact]) -> list[dict]:
    """The dishes that go with it, without what they don't like."""
    return [
        dish
        for dish in dishes
        if moment.suits(dish["name"], occasion) and remembering.liking(tastes, dish) >= 0
    ]


async def _with_suitable(
    state: State, runtime: Run, dishes: list[dict], wanted: tuple[Occasion, ...]
) -> tuple[list[dict], tuple[Occasion, ...]]:
    """A search shows three dishes of each restaurant, so look for a few more that suit the moment.
    Also returns what to go by: the first of `wanted` that there is something for."""
    known = {kind for kind, _ in state.get("shown") or []} if state["request"].get("new") else set()
    cuisines = {dish["restaurant_cuisine"] for dish in dishes}
    tastes = _tastes(state, runtime)

    def kinds(occasion: Occasion) -> set[str]:
        return {rules.dish_kind(d["name"]) for d in _suitable(dishes, occasion, tastes)} - known

    for number, occasion in enumerate(wanted):
        there = kinds(occasion)
        others = [k for k in moment.to_look_for(occasion, cuisines) if k not in there | known]
        for kind in others[:MOST_LOOKED_FOR] if len(there) < MOST_SUGGESTED else []:
            found = await _search(runtime.context.tools, state, {"query": kind, "limit": 30})
            if found.code != "NOTHING_FITS":
                hits = found.data["restaurants"]
                more = [dish for hit in hits for dish in _sold_by(hit, hit["matching_dishes"])]
                dishes = [*dishes, *_suitable(more, occasion, tastes)]
        if kinds(occasion):
            return dishes, wanted[number:]
    return dishes, ()


def _why_now(request: dict, runtime: Run, listed: list[dict], suits: tuple[Occasion, ...]) -> str:
    """ "It's raining in Mumbai, so ...", if the list does start with those dishes."""
    if not suits:
        return ""
    fits = [moment.suits(dish["name"], suits[0]) for dish in listed]
    if not fits[0] or fits != sorted(fits, reverse=True):
        return ""
    named = request.get("occasion") not in (None, occasions.NOW, occasions.WEATHER)
    return moment.why(suits[0], runtime.context.moment.city, asked=named)


def _not_shown(dishes: list[dict], known: list[list[str]], whatever: bool) -> list[dict]:
    """The dishes that this chat hasn't listed yet. If they want whatever else there is, the same
    dish from another restaurant isn't something else."""
    if whatever:
        kinds = {kind for kind, _ in known}
        return [dish for dish in dishes if rules.dish_kind(dish["name"]) not in kinds]
    return [dish for dish in dishes if _kind_and_place(dish) not in known]


async def _no_more(state: State, runtime: Run) -> dict:
    """They want to see more, and this chat has listed all of it."""
    request, limits = state["request"], _limits_said(state)
    if _is_specific(request):  # so go on with everything else
        note = "That's all there is of that."
        if request["restaurant"] and not request["dishes"]:
            note = f"That's everything {request['restaurant']} has for you."
        whatever = dict.fromkeys((*_SPECIFICS, "restaurant_id")) | {"dishes": []}
        wider = {"suggest": True, "show": MOST_SUGGESTED, "not_there": note}
        return await menu(state | {"request": request | whatever | wider}, runtime)
    if limits:
        text = f'That\'s everything {limits}. Say "no limit" to see more, or name a dish.'
        reply = _say(state, runtime, f"{request.get('not_there') or ''} {text}".strip())
        return {"offer": state["offered"]["offer"], "reply": reply, "next": "finish"}
    offer = state["offered"]["offer"]
    above = [item for option in (offer or {}).get("options", []) for item in option["items"]]
    kinds = {rules.dish_kind(item["name"]) for item in above}
    if above and all(kind in kinds for kind, _ in state["shown"]):
        text = "Those above are all the dishes that suit you. Which one would you like?"
        reply = _say(state, runtime, text)
        return {"offer": offer, "asked": True, "reply": reply, "next": "finish"}
    note = "You've seen everything that suits you now, so here is the best again."
    return await menu(state | {"shown": [], "request": request | {"not_there": note}}, runtime)


async def menu(state: State, runtime: Run) -> dict:
    """Show what there is, to choose from: the dishes they named, one restaurant's menu, or the
    best of everything. It puts nothing in the cart."""
    request, named = state["request"], state["request"]["dishes"][:MOST_SEARCHES]
    if (named or request["spice"]) and (why := await _not_there(state, runtime)):
        request = {**request, "restaurant_id": None, "not_there": why}
        state = state | {"request": request}
    most = max(1, min(request.get("show") or MOST_LISTED, MOST_LISTED))
    nonveg = "non-veg " if _only_nonveg(request) else ""
    kind = f"{request['spice']} {nonveg}" if request["spice"] else nonveg
    endings, more = [], f"more {kind}dishes that suit you"
    suits, about_weather = (), ""  # what the dishes go by, besides taste: the time or the weather
    notes = [note] if (note := request.get("not_there")) else []
    if restaurant_id := request.get("restaurant_id"):
        found = await _model_call(state, runtime, "get_menu", {"restaurant_id": restaurant_id})
        place = found.data["restaurant"]
        dishes = _sold_by(place, found.data["dishes"])
        if not dishes or not found.data["deliverable"]:  # it may have closed since they chose it
            why = await _search(runtime.context.tools, state, {"query": place["name"]})
            return _instead(state, runtime, [why])
        spice = SPICE_FILTERS.get(request["spice"], {})
        lowest, highest = spice.get("min_spice", 0), spice.get("max_spice", 5)
        spiced = [dish for dish in dishes if lowest <= dish["spice_level"] <= highest]
        lists = [[dish for dish in spiced if _is_called(dish, name)] for name in named] or [spiced]
        if not any(lists):
            lists, kind = [dishes], nonveg
        elif not named and not spice and (hidden := found.data["hidden_count"]):
            why = "are vegetarian, or " if nonveg else ""
            endings = [f"Its other {hidden} dishes {why}don't fit your diet, allergies or limits."]
        these = f" these {kind}dishes" if kind else ""
        what, more = f"{place['name']} has{these}", f"{place['name']} also has{these}"
    else:
        sold, nothing = await _all_there_is(state, runtime, request)
        if not sold:
            return _instead(state, runtime, nothing)
        lists = list(sold.values())
        wanted, about_weather = _occasions(request, runtime)
        if wanted:
            asked = state | {"request": request}
            fitting, suits = await _with_suitable(asked, runtime, lists[0], wanted)
            if suits and request.get("occasion"):  # they asked for those, so only those
                fitting = _suitable(fitting, suits[0], _tastes(state, runtime))
            elif request.get("occasion"):  # there are none, or no others: go on with the rest
                if any(moment.suits(kind, wanted[0]) for kind, _ in state.get("shown") or []):
                    notes.append("That's all there is of that.")
                request = {**request, "occasion": None}
            lists = [fitting]
        if named and most > 1 and _is_one_dish(chain(*lists)):
            # The web app puts them next to each other, the lowest price first. So we do too, or
            # "the first one" would be another dish here than there.
            order = "rating" if wants_best(state["heard"]) else "price"
            request = {**request, "sort": request.get("sort") or order}
        what = f"you can have{f' these {kind}dishes' if kind else ''}"
        if request.get("whole"):
            what = "here's the menu"
        if named:
            notes += [result.message for result in nothing]
            names = f"{kind}{' and '.join(sold)}"
            what, more = f"here's what I found for {names}", f"here's more {names}"

    known, sort = state.get("shown") or [], request.get("sort")
    if request.get("suggest"):
        what = "dishes that suit you" if sort else "the best rated dishes that suit you"
        endings = ['You can also name a dish or cuisine, or say "menu" to see more.']
        if known:
            endings = ['Say "show more" for others, or name a dish or a cuisine.']
    if most == 1:
        what, more, endings = "my pick for you", "my pick for you", []

    tastes = _tastes(state, runtime)
    habits = runtime.context.memories.habits
    lists = [_best_first(dishes, request, tastes, habits, suits) for dishes in lists]
    if request.get("new"):  # not what they have seen already
        whatever = not (named or restaurant_id)
        others = [_not_shown(dishes, known, whatever) for dishes in lists]
        if not any(others):
            return await _no_more(state | {"request": request}, runtime)
        what, lists = what if others == lists else more, others
    if sort:
        what += f", {FIRST[sort]} first"
    # Taking turns, so that every dish they named gets a fair share of the list.
    mixed = [dish for turn in zip_longest(*lists) for dish in turn if dish]
    dishes = list({dish["id"]: dish for dish in mixed}.values())
    if request.get("suggest"):
        in_cart = {item["dish_id"] for item in state["cart"]["items"]}
        dishes = [dish for dish in dishes if dish["id"] not in in_cart] or dishes
    if len(dishes) > most > 1 and not request.get("suggest"):
        if request.get("whole"):
            kinds = ", ".join(sorted({dish["cuisine"] for dish in chain(*sold.values())}))
            endings.append(
                'There is more on the menu: say "show more", or name a dish, a restaurant or a '
                f"cuisine: {kinds}."
            )
        else:
            endings.append(
                'There is more: say "show more", or name a dish, a cuisine or a restaurant.'
            )
    elif not endings and not restaurant_id and _limits_said(state):
        endings = ['To see more, say "no limit".']
    listed = sorted(dishes[:most], key=lambda d: [d in some for some in lists].index(True))
    if request.get("suggest") and not state["reply"]:  # not after "I'll remember that you like..."
        why_now = _why_now(request, runtime, listed, suits)
        why = remembering.why_these(tastes, listed)
        often = [kind for kind in habits if kind == rules.dish_kind(listed[0]["name"])]
        if often and not why:
            why = f"You often order {often[0]}"
        if most > 1:
            notes.append(_hello(state, runtime))
            why = f"{why}, so that comes first" if why and not known else ""
        if why_now and (request.get("occasion") or not (why or known)):
            why = why_now
        notes += [about_weather] if about_weather else []
        notes += [f"{why}."] if why else []
    if suits and moment.suits(listed[0]["name"], suits[0]):  # so it isn't the rating that decided
        what = what.replace("the best rated dishes", "dishes")
    heading = f"{what}:" if restaurant_id and most > 1 else _within(state, f"{what}:")
    said = " ".join(note for note in notes if note)
    now = state | {"request": request}
    return {"request": request} | _offer(
        now, runtime, said, heading, listed, " ".join(endings), sort
    )


async def restaurants(state: State, runtime: Run) -> dict:
    """The places that deliver something they can have, to choose one. Code writes the list."""
    request, notes = state["request"], []
    wish = SPICE_FILTERS.get(request["spice"], {}) | {"cuisine": request["cuisine"]}
    diet = {key: value for key, value in state["limits"].items() if key == "diet"}
    # Without what they asked for, there are still the other places, and then those over the limit.
    for filters, limits in ((wish, state["limits"]), ({}, state["limits"]), ({}, diet)):
        now = state | {"limits": limits}
        found = await _search(runtime.context.tools, now, {"limit": MOST_PLACES, **filters})
        if found.code != "NOTHING_FITS":
            break
        notes += [found.message] if found.message not in notes else []
    closed = found.data["closed"] if found.data else []
    if found.code == "NOTHING_FITS" and not closed:
        return _instead(state, runtime, [found])
    hits = found.data["restaurants"]
    names = [hit["name"] for hit in hits]
    if hits and names == state["offered"].get("places"):
        text = " ".join([*notes, "The list above has all of them. Which one would you like?"])
        return {"places": names, "reply": _say(state, runtime, text), "next": "finish"}
    heading = "Every restaurant here is closed right now:"
    if hits:
        kind = f"{hits[0]['cuisine'].removesuffix('s')} " if filters.get("cuisine") else ""
        heading = f"{len(hits)} {kind}restaurants deliver to you now, best rated first:"
        if len(hits) == 1:
            heading = f"one {kind}restaurant delivers to you now:"
        heading = _within(now, heading)
        heading = " ".join([*notes, heading[0].upper() + heading[1:]])
    cards = [
        {key: hit[key] for key in ("id", "name", "cuisine", "rating", "eta_minutes")}
        # A dish for its picture. All of a place's dishes close when it does.
        | {key: hit["matching_dishes"][0][key] for key in ("closes_at",)}
        | {"dish": hit["matching_dishes"][0]["name"]}
        for hit in hits
    ]
    cards += [place | {"closed": True} for place in closed]
    runtime.context.emit({"type": "restaurants", "heading": heading, "restaurants": cards})
    lines = [
        f"{number}. {hit['name']}: {hit['cuisine']}, rated {hit['rating']}, "
        f"about {hit['eta_minutes']} minutes"
        for number, hit in enumerate(hits, 1)
    ]
    if closed:
        lines.append(f"Closed now: {', '.join(place['name'] for place in closed)}.")
    ending = "There is no minimum order. Which one would you like?"
    if not hits:
        ending = "None of them is taking orders right now."
        if opening := [place["opens_at"] for place in closed if place["opens_at"]]:
            first = min(map(datetime.fromisoformat, opening))
            ending = f"The first one opens at {rules.clock(first)}."
    reply = _say(state, runtime, "\n".join([heading, *lines, ending]))
    return {"places": names, "asked": True, "reply": reply, "next": "finish"}


async def add(state: State, runtime: Run) -> dict:
    """Put a dish they took, or an earlier order, in the cart. The server checks each dish again,
    as it always does."""
    tools, offer, cart = runtime.context.tools, state["offer"], state["cart"]
    [order] = offer["options"]
    allergens, limits = state.get("allergens", []), dict(state.get("limits", {}))
    if order.get("over_limit"):  # for the time we told them, and they took it. Money comes next
        limits["max_eta_minutes"] = None
    has = {item["dish_id"]: item["quantity"] for item in cart["items"]}
    # At least as many as there are, so that asking twice doesn't double it
    items = [i | {"quantity": max(i["quantity"], has.get(i["dish_id"], 0))} for i in order["items"]]
    taken = {item["dish_id"] for item in items}
    old = [dish_id for dish_id in offer.get("instead_of") or [] if dish_id not in taken]
    request, now = state["request"], state | {"limits": limits}
    notes = [order["note"]] if order.get("note") else []
    if total := _too_much(now, items, old):
        if total > (order.get("asked_first") or 0):
            then = request if request.get("dishes") else None
            question = _ask_first(now, runtime, order | {"items": items}, total, old, then)
            return {"limits": limits, **question}
        notes.append(f"Your {_whose_limit(now)} no longer counts for this order.")
        limits["max_total"] = None
    left_out: list[str] = []
    for item in items:
        result = await tools.call(
            "add_to_cart",
            dish_id=item["dish_id"],
            quantity=item["quantity"],
            mode="set",
            exclude_allergens=allergens,
            max_total=_price_limit(limits),
            hold_to_limit=not old,  # which is still in the cart now
        )
        if result.ok:
            cart = result.data
        elif result.message not in left_out:
            left_out.append(result.message)
    runtime.context.emit({"type": "cart"})
    cart, removed = await _drop_unsafe(tools, runtime, cart, allergens, limits.get("diet"))
    left_out += removed

    update = {"offer": None, "changed": True, "limits": limits}
    update |= {"agreed_total": total} if total else {}
    if not taken & {item["dish_id"] for item in cart["items"]}:
        reply = _say(state, runtime, " ".join([*left_out, "What would you like instead?"]))
        return {**update, "cart": cart, "asked": True, "reply": reply, "next": "finish"}
    if old:
        for dish_id in old:  # only now that there is something to have instead
            result = await tools.call("add_to_cart", dish_id=dish_id, quantity=0, mode="set")
            cart = result.data if result.ok else cart
        runtime.context.emit({"type": "cart"})
    if not order.get("note"):
        notes = [claims.what_changed(state["cart"], cart), *order.get("missing", []), *notes]
    reply = _say(state, runtime, " ".join([*notes, *left_out]))
    after = "checkout"
    if request.get("dishes"):  # "yes, and a coke", or "yes, and do you have coke?"
        after = "look" if request["add"] else "menu"
    return {**update, "cart": cart, "reply": reply, "next": after}


async def checkout(state: State, runtime: Run) -> dict:
    """Preview the order and wait for yes. Only if the cart changed or the user asked."""
    tools = runtime.context.tools
    asked_for_it = state["request"].get("intent") == "checkout"
    if not (asked_for_it or state["changed"]):
        return {} if state["reply"] else {"reply": _say(state, runtime, "What would you like?")}
    if not state["cart"]["items"]:
        return {"reply": _say(state, runtime, "Your cart is empty. What would you like?")}

    limits = state.get("limits", {})
    result = await tools.call("preview_order", max_total=_price_limit(limits))
    if result.code == "OVER_MAX_TOTAL":
        over = result.message.split(". ")[0]  # the rest is for assistants that don't ask
        question = f"{over}. Go on anyway? Or tell me what to take out."
        return {"pending_limit": True, "reply": _say(state, runtime, question)}
    if not result.ok:
        return {"reply": _say(state, runtime, result.message)}
    preview = result.data
    places = _by_place(preview["items"]).items()
    dishes = " ".join(f"From {place}: {_listed(items)}." for place, items in places)
    lines = [
        f"{dishes} Total Rs {preview['total']}, about {preview['eta_minutes']} minutes, "
        f"to {preview['address']}."
    ]
    longest = limits.get("max_eta_minutes")
    if longest and preview["eta_minutes"] > longest:
        lines.append(f"That's longer than the {longest} minutes you asked for.")
    lines.extend(preview["warnings"])
    lines.append("Reply yes to place the order.")
    pending = {
        "confirmation_id": preview["confirmation_id"],
        "total": preview["total"],
        "requires": preview["requires"],
        "budget": state["cart"]["limits"]["default_budget"],
    }
    return {"pending": pending, "reply": _say(state, runtime, "\n".join(lines))}


async def confirm(state: State, runtime: Run) -> dict:
    """The user said yes. Over budget or over Rs 2,000 needs a second yes."""
    pending = state["pending"]
    total, requires = pending["total"], pending["requires"]
    reasons = []
    if rules.CONFIRM_HIGH_VALUE in requires:
        reasons.append(f"over Rs {rules.HIGH_VALUE_LIMIT}")
    # Unless they said yes to this much when a dish took it over their budget
    if rules.CONFIRM_OVER_BUDGET in requires and total > (state.get("agreed_total") or 0):
        reasons.append(f"over your budget of Rs {pending['budget']}")
    if reasons and not pending.get("asked_again"):
        question = (
            f"Please check: Rs {total} is {' and '.join(reasons)}. "
            f"Reply yes again to place the order for Rs {total}."
        )
        return {
            "pending": {**pending, "asked_again": True, "made_sure": False},
            "reply": _say(state, runtime, question),
            "next": "finish",
        }

    result = await runtime.context.tools.call(
        "place_order",
        confirmation_id=pending["confirmation_id"],
        **{flag: True for flag in requires},
    )
    if result.ok:
        order = result.data
        text = (
            f"{_to(runtime, f'Order #{order["order_id"]} is placed')}: Rs {order['total']}, about "
            f"{order['eta_minutes']} minutes. Ask me to track it, or to cancel it before they "
            "start cooking."
        )
        runtime.context.emit({"type": "cart"})
        runtime.context.emit({"type": "order", "order_id": order["order_id"]})
        return {
            "pending": None,
            "limits": {k: v for k, v in state.get("limits", {}).items() if k == "diet"},
            "agreed_total": 0,
            "reply": _say(state, runtime, text),
            "next": "finish",
        }
    if result.code in ("CONFIRMATION_EXPIRED", "CART_CHANGED"):
        reply = _say(state, runtime, "Your cart or the preview changed, so here it is again.")
        cart = (await runtime.context.tools.call("view_cart")).data
        return {"pending": None, "cart": cart, "changed": True, "reply": reply, "next": "checkout"}
    return {"pending": None, "reply": _say(state, runtime, result.message), "next": "finish"}


def _order_text(order: dict) -> str:
    places = " and ".join(_by_place(order["items"]))
    text = f"Order #{order['order_id']} from {places} is {order['status']}."
    if order["status"] not in ("DELIVERED", "CANCELLED"):
        text += f" {order['status_note']}"
    return text


async def manage(state: State, runtime: Run) -> dict:
    """Track, cancel, show or empty the cart, or take no for an answer. A no changes nothing."""
    tools, cart = runtime.context.tools, state["cart"]
    intent, order_id = state["request"]["intent"], state["request"].get("order_id")
    sure = state["request"].get("sure", True)
    if intent == "empty_cart" and cart["items"] and not sure:
        waiting = {"intent": "empty_cart"}
        reply = _say(state, runtime, "Shall I take everything out of your cart?")
        return {"pending_sure": waiting, "asked": True, "reply": reply}
    if intent == "decline" and cart["items"] and _asks_too_much(state["offered"]["offer"]):
        text = (
            'Okay, I\'ve left that out. Say "checkout" to order what is in your cart, or tell me '
            "what you'd like instead."
        )
    elif intent == "decline" and cart["items"]:
        text = (
            "Okay, I haven't placed anything. Your cart is as it was: say checkout when you're "
            "ready, or tell me what to change."
        )
    elif intent == "decline":
        text = "Okay. What would you like instead?"
    elif intent == "view_cart":
        text = f"Your cart: {_cart_line(cart)}." if cart["items"] else "Your cart is empty."
    elif intent == "empty_cart":
        for item in cart["items"]:
            await tools.call("add_to_cart", dish_id=item["dish_id"], quantity=0, mode="set")
        runtime.context.emit({"type": "cart"})
        text = "Your cart is empty now. What would you like?"
    else:
        result = await tools.call("track_order", order_id=order_id)
        if result.ok and intent == "cancel" and result.data["cancellable"] and not sure:
            order = result.data
            question = f"Shall I cancel order #{order['order_id']}, Rs {order['total']}?"
            waiting = {"intent": "cancel", "order_id": order["order_id"]}
            reply = _say(state, runtime, question)
            return {"pending_sure": waiting, "asked": True, "reply": reply}
        if result.ok and intent == "cancel":
            result = await tools.call("cancel_order", order_id=result.data["order_id"])
        text = _order_text(result.data) if result.ok else result.message
        if result.ok:  # the web app follows this order live
            runtime.context.emit({"type": "order", "order_id": result.data["order_id"]})
    return {"reply": _say(state, runtime, text)}


# Where it goes is on the bill, but the models read the history, and they have no use for it.
_ADDRESS = re.compile(r"(\bTotal Rs \d+, about \d+ minutes), to .+\.(?=\n|$)")


async def finish(state: State, runtime: Run) -> dict:
    """Remember the exchange as plain text; drop this turn's tool messages."""
    said = "\n\n".join(state["reply"])
    history = [
        *state.get("history", []),
        {"role": "user", "text": state["message"]},
        {"role": "assistant", "text": _ADDRESS.sub(r"\1.", said) or "Done."},
    ]
    if not state["reply"]:
        _say(state, runtime, "Done.")
    return {"history": history[-HISTORY_KEPT:], "scratch": []}


def build_graph(checkpointer):
    graph = StateGraph(State, context_schema=Turn)
    nodes = {
        "begin": begin,
        "route": route,
        "look": look,
        "agent": agent,
        "tools": call_tools,
        "quantity": set_quantity,
        "menu": menu,
        "restaurants": restaurants,
        "add": add,
        "checkout": checkout,
        "confirm": confirm,
        "manage": manage,
        "finish": finish,
    }
    for name, node in nodes.items():
        graph.add_node(name, node)

    def chosen(state: State) -> str:
        return state["next"]

    graph.add_edge(START, "begin")
    graph.add_edge("begin", "route")
    after_route = [
        *("look", "menu", "restaurants", "add", "quantity", "checkout", "confirm", "manage"),
        "finish",
    ]
    graph.add_conditional_edges("route", chosen, after_route)
    graph.add_conditional_edges("add", chosen, ["look", "menu", "checkout", "finish"])
    graph.add_conditional_edges("menu", chosen, ["checkout", "finish"])
    graph.add_conditional_edges("restaurants", chosen, ["finish"])
    graph.add_conditional_edges("look", chosen, ["agent", "menu", "checkout", "finish"])
    graph.add_conditional_edges("agent", chosen, ["tools", "menu", "checkout"])
    graph.add_conditional_edges("tools", chosen, ["agent", "checkout", "finish"])
    graph.add_conditional_edges("quantity", chosen, ["checkout", "finish"])
    graph.add_conditional_edges("confirm", chosen, ["checkout", "finish"])
    graph.add_edge("checkout", "finish")
    graph.add_edge("manage", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
