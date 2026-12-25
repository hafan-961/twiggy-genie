"""One chat turn as a LangGraph graph (docs/plan.md, section 7).

The model reads the message and picks dishes. Code decides whether to ask or act,
what counts as "yes", and when place_order is called.

    begin ─► route ─┬─► ask / menu / confirm / manage / quantity / replace / add
                    └─► look ─► agent ⇄ tools
                                  └─► checkout (preview, then wait for yes) ─► finish

Model calls are slow, so a normal order takes two: one to read the message and one to pick a
dish. Code searches in between, and the model's reply comes along with its choice. If nothing
fits, code says why and offers dishes that do, so that takes only the first.
"""

import difflib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.agent import prompts
from app.agent.llm import Model, Request, Usage
from app.agent.tools import MODEL_TOOLS, REPLY, McpTools, ToolResult, as_text
from app.agent.wording import (
    asks_for_everything,
    asks_for_restaurants,
    asks_to_see,
    choice,
    claims_a_change,
    is_a_name,
    is_checkout,
    is_greeting,
    is_no,
    is_question,
    is_vague,
    is_yes,
    is_yes_to_an_order,
    looks_elsewhere,
    names_a_dish,
    only_lifts_limits,
    picked_place,
    wants_restaurant_list,
)
from app.core import rules
from app.core.schemas import MAX_RUPEES

MAX_ROUNDS = 5
MOST_SEARCHES = 4  # at once, for a message that names several dishes
HISTORY_KEPT = 16
MOST_SUGGESTED = 3  # when nothing fits
MOST_LISTED = 8  # when they ask for a menu
MOST_PLACES = 8  # when they ask for restaurants
SPICE_FILTERS = {"spicy": {"min_spice": 4}, "mild": {"max_spice": 2}}  # out of 5
# What the web app shows of a listed dish
ON_A_CARD = (
    *("id", "name", "price", "veg_type", "spice_level", "eta_minutes"),
    *("restaurant_id", "restaurant_name", "cuisine", "city", "distance_km"),
    *("jain_friendly", "allergens", "rating", "prep_minutes", "closes_at"),
)


class State(TypedDict, total=False):
    # Kept for the whole conversation
    history: list[dict]  # {"role": "user" or "assistant", "text"}
    allergens: list[str]  # stated in chat; only ever grows
    limits: dict  # max_total, max_eta_minutes, diet. None: taken back. An order keeps only the diet
    # Set by one turn, answered by the next, and only the next
    offered: dict  # last turn's six below, moved aside while this turn runs
    pending: dict | None  # a previewed order waiting for yes
    pending_replace: dict | None  # an add_to_cart waiting for "empty the other cart?"
    pending_diet: dict | None  # a request against the diet asked for earlier: "after all?"
    pending_more: bool | None  # "something else from there?", about the cart. See _greet
    offer: dict | None  # dishes to choose from, or the one being added. See _offer
    places: list[str] | None  # restaurants to choose from, by name
    asked: bool  # we just asked a clarifying question
    did_you_mean: bool  # that question was about the name of a restaurant
    # This turn
    message: str
    request: dict
    cart: dict
    changed: bool  # the cart was edited, so preview it
    scratch: list[BaseMessage]  # the model's tool calls and their results
    rounds: int
    reply: list[str]
    next: str
    seen: dict  # dish id -> name, for dishes shown to the model
    usage: dict  # model name -> calls, input_tokens, output_tokens


@dataclass
class Turn:
    """What one turn needs but must not be saved with the conversation."""

    model: Model
    tools: McpTools
    specs: list[dict]  # the tools, as described to the model
    emit: Callable[[dict], None]
    name: str = ""  # what to call the user, if we know


Run = Runtime[Turn]


def _say(state: State, runtime: Run, text: str) -> list[str]:
    """Send text to the user. Returns the reply so far."""
    reply = state.get("reply", [])
    runtime.context.emit({"type": "token", "text": ("\n\n" if reply else "") + text})
    return [*reply, text]


def _to(runtime: Run, words: str) -> str:
    """ "Happy to help" or "Happy to help, Asha". Code says the name, the model isn't asked to."""
    return f"{words}, {runtime.context.name}" if runtime.context.name else words


def _add_usage(total: dict, used: Usage) -> dict:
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


def _cart_line(cart: dict) -> str:
    if not cart["items"]:
        return "empty"
    return (
        f"{_listed(cart['items'])} from {cart['restaurant_name']}, Rs {cart['total']}, "
        f"about {cart['eta_minutes']} minutes"
    )


def wants_yes_or_no(state: State) -> bool:
    """Whether a yes or a no answers what we just asked, so that the web app can show buttons.
    Not for a preview, which `pending` stands for."""
    options = (state.get("offer") or {}).get("options", [])
    questions = ("pending_replace", "pending_diet", "pending_more", "did_you_mean")
    return len(options) == 1 or any(state.get(question) for question in questions)


# --- route: read the message, then decide ---


async def begin(state: State) -> dict:
    """Disarm whatever last turn offered, before anything that can fail. A later "yes"
    must never answer an older question than the one just shown."""
    keys = (
        "pending",
        "pending_replace",
        "pending_diet",
        "pending_more",
        "offer",
        "places",
        "asked",
    )
    return {"offered": {k: state.get(k) for k in keys}, **dict.fromkeys(keys)}


async def route(state: State, runtime: Run) -> dict:
    tools = runtime.context.tools
    message = state["message"]
    offered = state["offered"]
    pending, replace = offered["pending"], offered["pending_replace"]
    off_diet, offer = offered.get("pending_diet"), offered.get("offer")
    fresh: dict[str, Any] = {
        "pending": None,
        "pending_replace": None,
        "pending_diet": None,
        "pending_more": None,
        "offer": None,
        "places": None,
        "asked": False,
        "did_you_mean": False,
        "reply": [],
        "scratch": [],
        "rounds": 0,
        "changed": False,
        "seen": {},
        "usage": {},
        "request": {},
    }
    if pending and is_yes(message):
        return {**fresh, "pending": pending, "next": "confirm"}
    if replace and is_yes(message):
        return {**fresh, "pending_replace": replace, "next": "replace"}

    cart = (await tools.call("view_cart")).data
    if is_no(message):
        return {**fresh, "cart": cart, "request": {"intent": "decline"}, "next": "manage"}
    # A yes to "still choosing?" takes no dish. It gets the same answer as "hello".
    greets = is_greeting(message) or bool(offer and offer.get("still_choosing") and is_yes(message))
    number = choice(message, len(offer["options"])) if offer and not greets else None
    # "Any" takes a dish from a list, but only a yes empties a cart.
    if number is not None and (is_yes(message) or not offer.get("replace_cart")):
        taken = {"options": [offer["options"][number]], "replace_cart": offer.get("replace_cart")}
        return {**fresh, "cart": cart, "offer": taken, "next": "add"}
    listing = wants_restaurant_list(message)
    place = picked_place(message, offered.get("places") or [])
    if listing:
        request = Request(intent="menu", has_food_signal=False)
    elif place:
        request = Request(intent="menu", restaurant=place, has_food_signal=True)
    elif off_diet and is_yes(message):
        request = Request(**off_diet | {"agrees": True})
    elif offered["pending_more"] and is_yes(message):
        intent = "checkout" if is_yes_to_an_order(message) else "order"
        request = Request(intent=intent, has_food_signal=False)
    elif greets or (is_vague(message) and not cart["items"] and not any(offered.values())):
        request = Request(intent="order", has_food_signal=False)  # "hi": ask, without a model
    elif is_checkout(message):
        request = Request(intent="checkout", has_food_signal=True)
    elif only_lifts_limits(message):  # "no limit": the same as before, but without one
        request = _again(state.get("request") or {})
    else:
        names = {"user": "User", "assistant": "Genie"}
        earlier = [f"{names[m['role']]}: {m['text']}" for m in state.get("history", [])]
        request, used = await runtime.context.model.understand(
            prompts.UNDERSTAND.format(cart=_cart_line(cart)),
            prompts.CONVERSATION.format(earlier="\n".join(earlier) or "none", message=message),
        )
        fresh["usage"] = _add_usage({}, used)
        if request.restaurant and not is_a_name(request.restaurant):
            request.restaurant, request.has_food_signal = None, True  # "the best rated one"
        request.dishes = [dish for dish in request.dishes if names_a_dish(dish)]
        if request.intent == "order" and not request.dishes and asks_to_see(message):
            request.intent = "menu"
        await _spot_restaurant_number(tools, request, message)
        if request.intent in ("set_quantity", "edit") and is_question(message):
            request.intent = "other"  # which can't change the cart
        _read_nonveg(request, message, state, cart["limits"]["diet"])

    stated = {a.strip().lower() for a in request.new_allergens if a.strip()}
    stated |= set(rules.mentioned_allergens(message))
    allergens = sorted({*state.get("allergens", []), *stated})

    limits = dict(state.get("limits", {}))
    # "No limit" from earlier is over once the server holds none: the cart was emptied or the
    # limit turned back on. Sending it again would switch the limit off again.
    if limits.get("max_total", 0) is None and cart["limits"]["max_total"] is None:
        del limits["max_total"]
    for limit in rules.limits_taken_back(message):
        limits[limit] = None
        if str(getattr(request, limit)) not in message:  # the model may repeat the old one
            setattr(request, limit, None)
    max_total = request.max_total or rules.stated_limit(message)
    if max_total and max_total > 0:
        limits["max_total"] = max_total
    if request.max_eta_minutes and request.max_eta_minutes > 0:
        limits["max_eta_minutes"] = request.max_eta_minutes
    if request.diet == "nonveg":  # a wish for now, not a rule: they can still have a lassi with it
        limits.pop("diet", None)
    elif request.diet and limits.get("diet") != "jain":  # Jain is the stricter one, so it stays
        limits["diet"] = "jain" if re.search("jain|जैन", message.lower()) else request.diet

    cart, removed = await _drop_unsafe(tools, runtime, cart, allergens, limits.get("diet"))
    update = {
        **fresh,
        "allergens": allergens,
        "limits": limits,
        "cart": cart,
        "request": request.model_dump(),
    }
    for note in removed:
        update["reply"] = _say(update, runtime, note)
        update["changed"] = True

    if listing:
        return {**update, "next": "restaurants"}
    if off_diet and request.agrees and not request.dishes:
        request.dishes = off_diet["dishes"]
        update["request"] = request.model_dump()
    if not removed and (dish := await _against_diet(tools, request, limits, allergens)):
        if not (off_diet and request.agrees):
            diet = rules.DIET_NAMES[limits["diet"]]
            question = (
                f"You asked for {diet} food, so I've left out the {dish}. "
                "Would you like it after all?"
            )
            reply = _say(update, runtime, question)
            return {**update, "pending_diet": update["request"], "reply": reply, "next": "finish"}
        del limits["diet"]

    if replace and request.agrees:  # "yes, and add a dessert": do the first part, then the rest
        update |= await replace_cart(update | {"pending_replace": replace}, runtime)
        names = [item["name"].lower() for item in update["cart"]["items"]]
        request.dishes = [d for d in request.dishes if not any(d.lower() in n for n in names)]
        update["request"] = request.model_dump()
        rest = request.dishes or request.cuisine or request.intent in ("set_quantity", "edit")
        if update["next"] == "finish" or not rest:
            return update
    if greets and (greeting := _greet(state | update, runtime, offer)):
        # What they asked for before still counts: "no limit", or "cheaper" non-veg.
        return {**update, "request": state.get("request") or {}, **greeting}
    decision = await _decide(runtime, request, message, offered, update)
    return {**update, **decision}


def _greet(state: State, runtime: Run, offer: dict | None) -> dict | None:
    """Answer "hello" with where we were, if we were anywhere. It changes nothing."""
    cart = state["cart"]
    if items := cart["items"]:
        names = [item["name"] if item["quantity"] == 1 else _listed([item]) for item in items]
        count = sum(item["quantity"] for item in items)
        what = " and ".join(names) if len(names) < 3 else f"{count} dishes"
        again = bool(state.get("history"))
        hello = _to(runtime, "Hey again" if again else "Hi")
        text = (
            f"{hello}! You {'have' if again else 'still have'} {what} in your cart. "
            f"Would you like to add something else from {cart['restaurant_name']}?"
        )
        waiting = {"pending_more": True}
    elif not offer or offer.get("replace_cart"):
        return None
    elif len(offer["options"]) > 1:
        hello = "" if is_yes(state["message"]) else f"{_to(runtime, 'Hey again')}! Still choosing? "
        text = f"{hello}Take one of the dishes above, or tell me a dish, a mood or a budget."
        waiting = {"offer": {**offer, "still_choosing": True}, "asked": True}
    else:
        [option] = offer["options"]
        [first, *more] = option["items"]
        one = not more and first["quantity"] == 1
        what = f"the {first['name']}" if one else _listed(option["items"])
        text = (
            f"{_to(runtime, 'Hey again')}! Would you like {what} from {option['restaurant_name']}?"
        )
        waiting = {"offer": offer, "asked": True}
    return {**waiting, "reply": _say(state, runtime, text), "next": "finish"}


def _again(last: dict) -> Request:
    """The last request without its limits, if it was for food or a menu."""
    if last.get("intent") not in ("order", "menu"):
        return Request(intent="other", has_food_signal=False)
    return Request(**{**last, "agrees": False, "max_total": None, "max_eta_minutes": None})


def _read_nonveg(request: Request, message: str, state: State, profile_diet: str) -> None:
    """Whether they want to see only non-veg: now, or since their last message if this one just
    narrows it down ("cheaper", "anything else?")."""
    wants_food = request.intent in ("order", "menu", "edit")
    if rules.wants_nonveg(message):  # the model may have seen only the "veg" in it
        request.diet = "nonveg" if wants_food else None
    elif request.diet == "nonveg" and state.get("limits", {}).get("diet"):
        request.diet = None  # only plain words lift a diet they asked for earlier, not a guess
    elif wants_food and profile_diet == "nonveg" and _only_nonveg(state.get("request") or {}):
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
    if not diet or request.intent not in ("order", "edit"):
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
    tools: McpTools, runtime: Run, cart: dict, allergens: list[str], diet: str | None
) -> tuple[dict, list[str]]:
    """Take out anything already in the cart that a newly stated allergy or diet rules out."""
    avoid = rules.parse_allergens(allergens)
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
            return {k: found.data[k] for k in ("restaurant_id", "restaurant_name", "items")}
    return None


def _taken(request: Request, offer: dict | None) -> dict | None:
    """The dish they take from what we offered, in their own words: "the paneer one"."""
    options = offer["options"] if offer else []
    if not (request.agrees or request.intent in ("order", "edit", "set_quantity")):
        return None
    names = [name.lower() for name in (*request.dishes, request.refers_to) if name]
    place = (request.restaurant or "").lower()
    for option in options:
        dishes = " ".join(item["name"].lower() for item in option["items"])
        if place in option["restaurant_name"].lower() and any(name in dishes for name in names):
            return option
    # "yes, and a coke" says yes to a single dish, but not to a list. Nor does "yes, still looking".
    to_one = len(options) == 1 or options and not (names or offer.get("still_choosing"))
    return options[0] if request.agrees and to_one else None


async def _still_fits(tools: McpTools, order: dict, update: dict) -> bool:
    """Whether they could have all of an earlier order today. Asked before we suggest it."""
    menu = await tools.call("get_menu", restaurant_id=order["restaurant_id"])
    avoid = rules.parse_allergens(update["allergens"])
    fits = {d["id"] for d in menu.data["dishes"] if _suits(d, avoid, update["limits"])}
    return menu.data["deliverable"] and all(i["dish_id"] in fits for i in order["items"])


async def _decide(
    runtime: Run, request: Request, message: str, offered: dict, update: dict
) -> dict:
    """Ask one question, or act. `update` is what this turn knows so far."""
    tools = runtime.context.tools
    was_asked = bool(offered["asked"]) and not is_greeting(message)  # "hello" is no answer

    def ask(question: str) -> dict:
        return {"next": "finish", "asked": True, "reply": _say(update, runtime, question)}

    cart = update["cart"]
    intent = request.intent
    items = cart["items"]
    if intent in ("track", "cancel", "view_cart", "decline", "empty_cart"):
        if intent == "cancel" and offered["pending"]:
            intent = "decline"  # "cancel that" before it was ever placed
        return {"next": "manage", "request": {**update["request"], "intent": intent}}
    taken = _taken(request, offered.get("offer"))
    # With something in the cart, "the same" means that, not their last order.
    if taken or request.repeat == "usual" or (request.repeat and not items):
        option = taken or await _earlier_order(tools, request)
        if not option:
            where = f" from {request.restaurant}" if request.restaurant else ""
            return ask(f"I can't find an earlier order of yours{where}. What would you like?")
        dishes, restaurant = option["items"], option["restaurant_name"]
        if intent == "other" and not taken:  # "what's my usual?"
            question = f"That's {_listed(dishes)} from {restaurant}. Would you like it again?"
            return {**ask(question), "offer": {"options": [option]}}
        names = " ".join(dish["name"].lower() for dish in dishes)
        others = [dish for dish in request.dishes if dish.lower() not in names]
        if len(dishes) == 1 and not others and (request.quantity or 1) > 1:
            option = {**option, "items": [{**dishes[0], "quantity": request.quantity}]}
        rest = {**update["request"], "intent": "order", "dishes": others, "repeat": None}
        # "Yes, but make it two" agrees to emptying the cart, if that was the question.
        replace = bool(taken and request.agrees and offered["offer"].get("replace_cart"))
        order = {"options": [option], "replace_cart": replace}
        return {"next": "add", "offer": order, "request": rest}
    narrowed = request.restaurant or request.dishes or request.cuisine or request.spice
    lifted = not narrowed and only_lifts_limits(message)
    # "My limit is 800 then", when their order was over it. "No limit" may be about a list.
    if items and (intent == "other" and request.max_total or lifted and not offered.get("offer")):
        return {"next": "checkout", "changed": True}
    if lifted:
        intent = "menu"
    if intent == "unclear":
        return ask(
            "Sorry, I didn't understand that. Which dish or cuisine would you like? "
            'You can also say "menu" to see what suits you.'
        )
    asked_for = update["request"]
    if request.restaurant and intent in ("order", "edit", "menu"):
        place = await _find_restaurant(tools, request.restaurant, update["allergens"])
        if (question := place.pop("question", None)) and not was_asked:
            return {**ask(question), "did_you_mean": True}
        asked_for = {**asked_for, **place}
    if intent == "menu":
        if not narrowed and not lifted and not looks_elsewhere(message):
            # "Give me the menu": of the one place we were just talking about, if there is one.
            options = (offered.get("offer") or {}).get("options", [])
            places = {o["restaurant_id"] for o in options} or {cart["restaurant_id"]}
            asked_for["restaurant_id"] = places.pop() if len(places) == 1 else None
        return {"next": "menu", "request": asked_for}
    if intent == "checkout":
        return {"next": "checkout"}

    if intent in ("set_quantity", "edit"):
        if not items and not request.dishes and not was_asked:
            return ask("Your cart is empty, so there's nothing to change yet. What would you like?")
        if request.unclear_reference and len(items) > 1 and not was_asked:
            return ask(f"Which one do you mean: {' or '.join(i['name'] for i in items)}?")
    if intent == "set_quantity" and items and request.quantity is not None:
        wanted = (request.refers_to or next(iter(request.dishes), "")).lower()
        matches = [i for i in items if wanted and wanted in i["name"].lower()]
        if len(items) == 1 or len(matches) == 1:
            target = (matches or items)[0]["dish_id"]
            return {"next": "quantity", "request": {**update["request"], "refers_to": target}}
        if not was_asked:
            return ask(f"Which one: {' or '.join(i['name'] for i in items)}?")

    if intent == "order" and not _narrowed(request, message) and not was_asked:
        order = None if items else await _earlier_order(tools, request)
        if order and await _still_fits(tools, order, update):
            before = f"{_listed(order['items'])} from {order['restaurant_name']}"
            hello = _to(runtime, "Happy to help")
            question = f"{hello}. Would you like {before} again, or something else?"
            return {**ask(question), "offer": {"options": [order]}}
        # One question, but with something to say yes to.
        place = {"restaurant_id": cart["restaurant_id"], "suggest": True}
        return {"next": "menu", "request": asked_for | place}
    return {"next": "look", "request": asked_for}


def _narrowed(request: Request, message: str) -> bool:
    """Is there anything to choose by? The model sometimes says no although it noted a diet."""
    said = ("dishes", "cuisine", "restaurant", "spice", "diet", "max_total", "max_eta_minutes")
    if any(getattr(request, field) for field in said):
        return True
    return request.has_food_signal and not is_vague(message)


async def _find_restaurant(tools: McpTools, name: str, allergens: list[str]) -> dict:
    """The restaurant the user named: its restaurant_id, a question ("did you mean"), or why it's
    not_there. Empty if several have that name."""
    everywhere = await tools.call("search_restaurants", exclude_allergens=allergens, limit=30)
    nearby = {r["name"].lower(): r for r in everywhere.data["restaurants"]}
    if exact := nearby.get(name.strip().lower()):
        return {"restaurant_id": exact["id"], "restaurant": exact["name"]}
    named = (await tools.call("search_restaurants", query=name)).data
    if len(named["restaurants"]) == 1:  # "Chaat Hub", if there is only one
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

    calls = [
        {"name": name, "args": args, "id": f"first-look-{number}"}
        for number, (name, args) in enumerate(_first_look(request, state["cart"]))
    ]
    if not calls:
        return {"next": "agent"}
    # The model sees these as calls of its own.
    return await call_tools(state | {"scratch": [AIMessage("", tool_calls=calls)]}, runtime)


def _first_look(request: dict, cart: dict) -> list[tuple[str, dict]]:
    """The menu and searches this message plainly needs: (tool, arguments) pairs."""
    if restaurant_id := request.get("restaurant_id"):
        return [("get_menu", {"restaurant_id": restaurant_id})]

    intent, calls = request["intent"], []
    if cart["items"] and intent in ("order", "edit"):
        # One restaurant per cart, so an addition or a swap should come from the same menu.
        calls.append(("get_menu", {"restaurant_id": cart["restaurant_id"]}))
        if intent == "edit":
            return calls

    spice = SPICE_FILTERS.get(request["spice"], {})
    if dishes := request["dishes"][:MOST_SEARCHES]:
        # A named dish decides on its own: a biryani counts wherever it is sold.
        searches = [{"query": dish, **spice} for dish in dishes]
    else:
        searches = [{"query": request["restaurant"], "cuisine": request["cuisine"], **spice}]
        if request["cuisine"] == "Healthy" and request["spice"] != "spicy":
            # That is also how the model reads "light", and two cities have no such restaurant.
            searches.append({**SPICE_FILTERS["mild"], "limit": 4})
    if any(any(search.values()) for search in searches) or (intent == "order" and not calls):
        calls += [("search_restaurants", search) for search in searches]
    return calls


def _allowed_tools(state: State) -> list[str]:
    """A question is answered without touching the cart."""
    question = state["request"]["intent"] == "other"
    return [tool for tool in MODEL_TOOLS if not (question and tool == "add_to_cart")]


async def agent(state: State, runtime: Run) -> dict:
    """Ask the model what to do next. It answers only in tool calls."""
    rounds = state["rounds"] + 1
    system = prompts.ACT.format(
        request=json.dumps({k: v for k, v in state["request"].items() if v not in (None, [])}),
        cart=as_text(state["cart"]) if state["cart"]["items"] else "empty",
        limits=json.dumps(
            {k: v for k, v in state["limits"].items() if v} | {"allergies": state["allergens"]}
        ),
        language=prompts.LANGUAGES[state["request"]["language"]],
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
    answer, used = await runtime.context.model.act(messages, specs)
    if not answer.tool_calls:  # plain text after all
        reply = {"name": "reply", "args": {"text": str(answer.text)}, "id": f"reply-{rounds}"}
        answer = AIMessage("", tool_calls=[reply])
    return {
        "scratch": [*state["scratch"], answer],
        "rounds": rounds,
        "usage": _add_usage(state["usage"], used),
    }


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


def _offer(state: State, runtime: Run, heading: str, dishes: list[dict], ending: str = "") -> dict:
    """Show dishes with their prices to choose from. Code writes the list, so it's always exact.
    Taking one only puts it in the cart: the order still needs its own yes.

    The web app gets the same dishes as data, just before the text."""
    quantity = max(state["request"].get("quantity") or 1, 1)
    lines, options = [heading], []
    for number, dish in enumerate(dishes, 1):
        name = f"{quantity} x {dish['name']}" if quantity > 1 else dish["name"]
        place = "" if dish["restaurant_name"] in heading else f" from {dish['restaurant_name']}"
        cost = f"Rs {dish['price'] * quantity}, about {dish['eta_minutes']} minutes"
        lines.append(f"{number}. {name}{place}: {cost}")
        item = {"dish_id": dish["id"], "name": dish["name"], "quantity": quantity}
        place = {key: dish[key] for key in ("restaurant_id", "restaurant_name")}
        options.append({**place, "items": [item], "over_limit": dish.get("over_limit", False)})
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
            # To send along when one is added, so that what they said in the chat counts there too
            "quantity": quantity,
            "exclude_allergens": state["allergens"],
            "max_total": _price_limit(state["limits"]),
        }
    )
    lines += [ending] if ending else []
    lines.append("Which one would you like?" if len(options) > 1 else "Would you like it?")
    reply = _say(state, runtime, "\n".join(lines))
    return {"offer": {"options": options}, "asked": True, "reply": reply, "next": "finish"}


def _limits_said(limits: dict) -> str:
    said = []
    if total := limits.get("max_total"):
        said.append(f"under Rs {total}")
    if minutes := limits.get("max_eta_minutes"):
        said.append(f"within {minutes} minutes")
    return " and ".join(said)


def _within(limits: dict, heading: str) -> str:
    """Limits from earlier in the chat still count, so a list says which: "Under Rs 300, ..."."""
    text = f"{said}, {heading}" if (said := _limits_said(limits)) else heading
    return text[0].upper() + text[1:]


def _price_limit(limits: dict) -> int | None:
    """What to send along with the cart. The server keeps the last limit it was given, also from
    another chat or assistant. So one the user takes back is replaced by the highest there is."""
    if "max_total" in limits:
        return limits["max_total"] or MAX_RUPEES
    return None


def _instead(state: State, runtime: Run, nothing: list[ToolResult]) -> dict:
    """Nothing fits: say why, and offer dishes that do. Never just "not available"."""
    request, reasons = state["request"], [result.message for result in nothing]
    if not_there := request.get("not_there"):
        reasons = [not_there, *(reasons if request["dishes"] else [])]
    why, found = " ".join(dict.fromkeys(reasons)), nothing[0].data
    dishes = found["instead"]
    if state["cart"]["items"]:
        # They may want something to go with it. Never turn to the cart: they asked for food.
        dishes = [dish for dish in dishes if dish["similar"]] or dishes
    if not dishes:  # not even over their limits: every restaurant is closed
        return {"reply": _say(state, runtime, why), "next": "finish"}
    if dishes[0]["over_limit"]:  # then they all are
        dishes = [dish for dish in dishes if dish["similar"]] or dishes
        heading = "The closest dishes for you, all over your limit:"
    else:  # the reason may have named the limits already
        limits = {} if found["reason"] == "limits" else state["limits"]
        heading = _within(limits, "you can have:")
    return _offer(state, runtime, f"{why} {heading}", dishes[:MOST_SUGGESTED])


async def _search(tools: McpTools, state: State, args: dict) -> ToolResult:
    """Search with the limits from the chat attached."""
    limits = state["limits"]
    args = {"limit": 8, **args, "exclude_allergens": state["allergens"]}
    if diet := limits.get("diet"):
        args[f"{diet}_only"] = True
    if longest := limits.get("max_eta_minutes"):
        args["max_eta_minutes"] = longest
    quantity = max(state["request"].get("quantity") or 1, 1)
    if total := limits.get("max_total"):
        args["max_price"] = max(total // quantity, 1)
    searches = [args]
    if state["request"].get("diet") == "nonveg":
        # The tool has no setting for this, but the server knows the word.
        nonveg = {**args, "query": f"non-veg {args.get('query') or ''}".strip()}
        searches = [nonveg] if _only_nonveg(state["request"]) else [nonveg, args]
    for search in searches:
        result = await tools.call("search_restaurants", **search)
        if not result.ok or result.data["restaurants"]:
            return result
    why = result.data["note"]
    if total and quantity > 1:  # the server only knows the price of one
        why = why.replace(f"under Rs {args['max_price']}", f"under Rs {total} for {quantity}")
    return ToolResult(result.data, code="NOTHING_FITS", message=why)


def _none_found(scratch: list[BaseMessage]) -> bool:
    """Whether every search of this turn came back empty."""
    searches = [m for m in scratch if m.type == "tool" and m.name == "search_restaurants"]
    return bool(searches) and all(m.content.startswith("NOTHING_FITS") for m in searches)


def _shown(dishes: list[str], seen: dict[str, str]) -> bool:
    """Whether a dish they named is among the ones we found. If they named none, any may do."""
    if not dishes:
        return bool(seen)
    return any(dish.lower() in name.lower() for dish in dishes for name in seen.values())


def _names(result: ToolResult) -> dict[str, str]:
    """The dishes a search or menu showed: id to name."""
    data = result.data or {}
    found = [d for hit in data.get("restaurants", []) for d in hit["matching_dishes"]]
    return {dish["id"]: dish["name"] for dish in [*data.get("dishes", []), *found]}


async def _model_call(state: State, runtime: Run, name: str, args: dict) -> ToolResult:
    """Run one tool the model asked for, with the chat's limits attached by code."""
    tools = runtime.context.tools
    limits, allergens = state["limits"], state["allergens"]
    if name not in _allowed_tools(state):
        return ToolResult(code="NOT_ALLOWED", message=f"You can't call {name}. Use reply.")

    if name == "search_restaurants":
        return await _search(tools, state, args)

    if name == "get_menu":
        result = await tools.call(name, **args)
        if result.ok:
            avoid = rules.parse_allergens(allergens)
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
        args["max_total"] = _price_limit(limits)
        args.pop("replace_cart", None)  # only the user can agree to empty a cart
        dish_id = str(args.get("dish_id", "")).upper()
        in_cart = {i["dish_id"] for i in state["cart"]["items"]}
        removing = args.get("mode") == "set" and args.get("quantity") == 0
        diet = limits.get("diet") or ("nonveg" if _only_nonveg(state["request"]) else None)
        if diet and not removing and dish_id not in {*state["seen"], *in_cart}:
            return ToolResult(
                code="DIET_BLOCKED",
                message=f"The user asked for {rules.DIET_NAMES[diet]} food. Add a dish from your "
                "search results.",
            )
    return await tools.call(name, **args)


def _check_reply(words: str, changed: bool, should_add: bool) -> ToolResult:
    """Whether the user may see this reply. If not, the model is told why and tries again."""
    if claims_a_change(words) and not changed:
        return ToolResult(
            code="NOTHING_CHANGED",
            message="You haven't changed the cart, so don't say you have. Call add_to_cart if the "
            "user asked for this dish, or reply differently.",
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
    seen = dict(state["seen"])
    cart = state["cart"]
    changed = state["changed"]
    nothing: list[ToolResult] = []  # searches that found nothing
    # For "a light dinner for two", choose. For "what do you recommend?" a suggestion is fine. Only
    # said once, in case the model has a reason.
    order = state["request"]["intent"] == "order" and "?" not in state["message"]
    should_add = order and state["rounds"] == 1
    update: dict[str, Any] = {"next": "agent"}
    replies: list[str] = []
    finished = True
    for call in scratch[-1].tool_calls:
        name, args = call["name"], dict(call["args"])
        words = str(args.pop("text" if name == "reply" else "say", None) or "").strip()
        if name == "reply":
            result = _check_reply(words, changed, should_add and bool(seen) and not changed)
        else:
            now = state | {"cart": cart, "seen": seen}
            result = await _model_call(now, runtime, name, args)
            seen |= _names(result)
        if result.ok and name == "add_to_cart":
            cart = result.data
            changed = True
            runtime.context.emit({"type": "cart"})
        if result.code == "DIFFERENT_RESTAURANT" and not update.get("pending_replace"):
            dish = seen.get(args.get("dish_id"), "that dish")
            if (args.get("quantity") or 1) > 1:
                dish = f"{args['quantity']} x {dish}"
            question = (
                f"Your cart has dishes from {cart['restaurant_name']}. "
                f"Should I empty it and add {dish} instead?"
            )
            args.pop("replace_cart", None)
            update |= {
                "pending_replace": args,
                "reply": _say(state, runtime, question),
                "next": "finish",
            }
        if result.code == "NOTHING_FITS":
            nothing.append(result)

        if result.ok and name in ("reply", "add_to_cart"):
            replies += [words] if words and words not in replies else []
        else:
            finished = False
        scratch.append(ToolMessage(content=result.for_model(), tool_call_id=call["id"], name=name))

    # Our own first look covers every restaurant, so then nothing fits for sure. Later on, the model
    # may have searched for something else although the menu it was given has what they want.
    sure = state["rounds"] == 0 or not _shown(state["request"]["dishes"], seen)
    if nothing and sure and _none_found(scratch) and not changed and update["next"] == "agent":
        update |= _instead(state, runtime, nothing)
    if update["next"] == "agent":
        if finished and replies:
            update |= {"reply": _say(state, runtime, " ".join(replies)), "next": "checkout"}
        elif state["rounds"] >= MAX_ROUNDS:
            sorry = "Sorry, I couldn't work that out. Could you put it another way?"
            update |= {"reply": _say(state, runtime, sorry), "next": "checkout"}
    return {
        "scratch": scratch,
        "seen": seen,
        "cart": cart,
        "changed": changed,
        **update,
    }


# --- steps that are code only ---


async def set_quantity(state: State, runtime: Run) -> dict:
    result = await runtime.context.tools.call(
        "add_to_cart",
        dish_id=state["request"]["refers_to"],
        quantity=max(state["request"]["quantity"], 0),
        mode="set",
        exclude_allergens=state["allergens"],
        max_total=_price_limit(state["limits"]),
    )
    if not result.ok:
        return {"reply": _say(state, runtime, result.message), "next": "finish"}
    runtime.context.emit({"type": "cart"})
    return {
        "cart": result.data,
        "changed": True,
        "reply": _say(state, runtime, "Updated."),
        "next": "checkout",
    }


def _sold_by(restaurant: dict, dishes: list[dict]) -> list[dict]:
    place = {f"restaurant_{key}": restaurant[key] for key in ("id", "name", "cuisine")}
    return [{**dish, **place} for dish in dishes]


async def menu(state: State, runtime: Run) -> dict:
    """Show what there is: one restaurant's menu, or dishes from all of them. Or only the best,
    if they gave us nothing to go on."""
    request, most, ending = state["request"], MOST_LISTED, ""
    by_place, nonveg = False, _only_nonveg(request)
    if restaurant_id := request.get("restaurant_id"):
        found = await _model_call(state, runtime, "get_menu", {"restaurant_id": restaurant_id})
        place = found.data["restaurant"]
        dishes = _sold_by(place, found.data["dishes"])
        if not dishes:
            why = await _search(runtime.context.tools, state, {"query": place["name"]})
            return _instead(state, runtime, [why])
        heading = f"{place['name']} has{' these non-veg dishes' if nonveg else ''}:"
        if hidden := found.data["hidden_count"]:
            why = "are vegetarian, or " if nonveg else ""
            ending = f"Its other {hidden} dishes {why}don't fit your diet, allergies or limits."
    else:
        nothing_yet = {"items": []}
        [(_, search)] = _first_look({**request, "intent": "order"}, nothing_yet)[:1]
        found = await _search(runtime.context.tools, state, {**search, "limit": 30})
        if found.code == "NOTHING_FITS":
            return _instead(state, runtime, [found])
        hits = found.data["restaurants"]
        dishes = [dish for hit in hits for dish in _sold_by(hit, hit["matching_dishes"])]
        by_place = asks_for_restaurants(state["message"]) and not request.get("not_there")
        what = f"you can have{' these non-veg dishes' if nonveg else ''}:"
        if by_place:
            what = f"the best {'non-veg ' if nonveg else ''}dish for you at each restaurant:"
        heading = f"{request.get('not_there') or ''} {_within(state['limits'], what)}".strip()
    if request.get("suggest"):
        in_cart = {item["dish_id"] for item in state["cart"]["items"]}
        dishes = [dish for dish in dishes if dish["id"] not in in_cart] or dishes
        at = f" at {dishes[0]['restaurant_name']}" if request["restaurant_id"] else ""
        most, hello = MOST_SUGGESTED, _to(runtime, "Happy to help")
        heading = f"{hello}. The best rated dishes that suit you{at}:"
        ending = 'You can also name a dish or cuisine, or say "menu" to see more.'
    dishes.sort(key=lambda d: (d["restaurant_cuisine"] == "Desserts", -d["rating"]))
    # The best of each kind, so that "(Large)" and "(Regular)" don't fill the list.
    best: dict[str, dict] = {}
    for dish in dishes:
        kind = dish["restaurant_id"] if by_place else rules.dish_kind(dish["name"])
        best.setdefault(kind, dish)
    if len(best) > most and not ending:
        ending = "There is more: just name a dish, a cuisine or a restaurant."
    elif not ending and not restaurant_id and _limits_said(state["limits"]):
        ending = 'To see more, say "no limit".'
    return _offer(state, runtime, heading, list(best.values())[:most], ending)


async def restaurants(state: State, runtime: Run) -> dict:
    """The places that deliver something they can have, to choose one. Code writes the list."""
    found = await _search(runtime.context.tools, state, {"limit": MOST_PLACES})
    closed = found.data["closed"] if found.data else []
    if found.code == "NOTHING_FITS" and not closed:
        return _instead(state, runtime, [found])
    hits = found.data["restaurants"]
    heading = _within(state["limits"], "restaurants that deliver to you:")
    if not hits:
        heading = "Every restaurant here is closed right now:"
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
    reply = _say(state, runtime, "\n".join([heading, *lines, ending]))
    names = [hit["name"] for hit in hits]
    return {"places": names, "asked": True, "reply": reply, "next": "finish"}


async def add(state: State, runtime: Run) -> dict:
    """Put a dish they took, or an earlier order, in the cart. The server checks each dish again,
    as it always does."""
    tools, offer, cart = runtime.context.tools, state["offer"], state["cart"]
    [order] = offer["options"]
    allergens, limits = state.get("allergens", []), state.get("limits", {})
    if order.get("over_limit"):  # we told them so, and they took it
        limits = {**limits, "max_total": None, "max_eta_minutes": None}
    has = {item["dish_id"]: item["quantity"] for item in cart["items"]}
    left_out: list[str] = []
    for item in order["items"]:
        result = await tools.call(
            "add_to_cart",
            dish_id=item["dish_id"],
            quantity=max(item["quantity"], has.get(item["dish_id"], 0)),
            mode="set",  # so that asking twice doesn't double it
            replace_cart=offer.get("replace_cart"),
            exclude_allergens=allergens,
            max_total=_price_limit(limits),
        )
        if result.code == "DIFFERENT_RESTAURANT":
            question = (
                f"Your cart has dishes from {cart['restaurant_name']}. Should I empty it and add "
                f"{_listed(order['items'])} from {order['restaurant_name']} instead?"
            )
            reply = _say(state, runtime, question)
            return {"offer": {**offer, "replace_cart": True}, "reply": reply, "next": "finish"}
        if result.ok:
            cart = result.data
        elif result.message not in left_out:
            left_out.append(result.message)
    runtime.context.emit({"type": "cart"})
    cart, removed = await _drop_unsafe(tools, runtime, cart, allergens, limits.get("diet"))
    left_out += removed

    update = {"offer": None, "cart": cart, "changed": True, "limits": limits}
    if not {i["dish_id"] for i in cart["items"]} & {i["dish_id"] for i in order["items"]}:
        reply = _say(state, runtime, " ".join([*left_out, "What would you like instead?"]))
        return {**update, "asked": True, "reply": reply, "next": "finish"}
    reply = _say(state, runtime, " ".join(["Good choice.", *left_out]))
    more = state["request"].get("dishes")
    return {**update, "reply": reply, "next": "look" if more else "checkout"}


async def replace_cart(state: State, runtime: Run) -> dict:
    """The user agreed to empty the other restaurant's cart."""
    latest = {
        "exclude_allergens": state.get("allergens", []),
        "max_total": _price_limit(state.get("limits", {})),
    }
    result = await runtime.context.tools.call(
        "add_to_cart", **{**state["pending_replace"], **latest, "replace_cart": True}
    )
    if not result.ok:
        reply = _say(state, runtime, result.message)
        return {"pending_replace": None, "reply": reply, "next": "finish"}
    runtime.context.emit({"type": "cart"})
    return {
        "pending_replace": None,
        "cart": result.data,
        "changed": True,
        "reply": _say(state, runtime, "Done, I started a new cart."),
        "next": "checkout",
    }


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
    if not result.ok:
        over = ' Or tell me a higher limit, or say "no limit".'
        hint = over if result.code == "OVER_MAX_TOTAL" else ""
        return {"reply": _say(state, runtime, result.message + hint)}
    preview = result.data
    items = _listed(preview["items"])
    lines = [
        f"From {preview['restaurant_name']}: {items}. Total Rs {preview['total']}, "
        f"about {preview['eta_minutes']} minutes, to {preview['address']}."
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
    if requires and not pending.get("asked_again"):
        reasons = []
        if rules.CONFIRM_HIGH_VALUE in requires:
            reasons.append(f"over Rs {rules.HIGH_VALUE_LIMIT}")
        if rules.CONFIRM_OVER_BUDGET in requires:
            reasons.append(f"over your budget of Rs {pending['budget']}")
        question = (
            f"Please check: Rs {total} is {' and '.join(reasons)}. "
            f"Reply yes again to place the order for Rs {total}."
        )
        return {
            "pending": {**pending, "asked_again": True},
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
            f"{order['eta_minutes']} minutes. Ask me to track or cancel it any time."
        )
        runtime.context.emit({"type": "cart"})
        runtime.context.emit({"type": "order", "order_id": order["order_id"]})
        return {
            "pending": None,
            "limits": {k: v for k, v in state.get("limits", {}).items() if k == "diet"},
            "reply": _say(state, runtime, text),
            "next": "finish",
        }
    if result.code in ("CONFIRMATION_EXPIRED", "CART_CHANGED"):
        reply = _say(state, runtime, "Your cart or the preview changed, so here it is again.")
        cart = (await runtime.context.tools.call("view_cart")).data
        return {"pending": None, "cart": cart, "changed": True, "reply": reply, "next": "checkout"}
    return {"pending": None, "reply": _say(state, runtime, result.message), "next": "finish"}


def _order_text(order: dict) -> str:
    text = f"Order #{order['order_id']} from {order['restaurant_name']} is {order['status']}."
    if order["status"] not in ("DELIVERED", "CANCELLED"):
        text += f" {order['status_note']}"
    return text


async def manage(state: State, runtime: Run) -> dict:
    """Track, cancel, show or empty the cart, or take no for an answer. A no changes nothing."""
    tools, cart = runtime.context.tools, state["cart"]
    intent, order_id = state["request"]["intent"], state["request"].get("order_id")
    if intent == "decline" and cart["items"]:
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
        if result.ok and intent == "cancel":
            result = await tools.call("cancel_order", order_id=result.data["order_id"])
        text = _order_text(result.data) if result.ok else result.message
        if result.ok:  # the web app follows this order live
            runtime.context.emit({"type": "order", "order_id": result.data["order_id"]})
    return {"reply": _say(state, runtime, text)}


async def finish(state: State, runtime: Run) -> dict:
    """Remember the exchange as plain text; drop this turn's tool messages."""
    history = [
        *state.get("history", []),
        {"role": "user", "text": state["message"]},
        {"role": "assistant", "text": "\n\n".join(state["reply"]) or "Done."},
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
        "replace": replace_cart,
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
        "look",
        "menu",
        "restaurants",
        "add",
        "quantity",
        "replace",
        "checkout",
        "confirm",
        "manage",
    ]
    graph.add_conditional_edges("route", chosen, [*after_route, "finish"])
    graph.add_conditional_edges("add", chosen, ["look", "checkout", "finish"])
    graph.add_conditional_edges("menu", chosen, ["checkout", "finish"])
    graph.add_conditional_edges("restaurants", chosen, ["finish"])
    graph.add_conditional_edges("look", chosen, ["agent", "menu", "checkout", "finish"])
    graph.add_edge("agent", "tools")
    graph.add_conditional_edges("tools", chosen, ["agent", "checkout", "finish"])
    for name in ("quantity", "replace"):
        graph.add_conditional_edges(name, chosen, ["checkout", "finish"])
    graph.add_conditional_edges("confirm", chosen, ["checkout", "finish"])
    graph.add_edge("checkout", "finish")
    graph.add_edge("manage", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
