"""One chat turn as a LangGraph graph (docs/plan.md, section 7).

The model reads the message and picks dishes. Code decides whether to ask or act,
what counts as "yes", and when place_order is called.

    begin ─► route ─┬─► ask / confirm / manage / quantity / replace
                    └─► look ─► agent ⇄ tools
                                  └─► checkout (preview, then wait for yes) ─► finish

Model calls are slow, so a normal order takes two: one to read the message and one to pick a
dish. Code searches in between, and the model's reply comes along with its choice.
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
from app.core import rules

MAX_ROUNDS = 5
MOST_SEARCHES = 4  # at once, for a message that names several dishes
HISTORY_KEPT = 16
DIET_NAMES = {"veg": "vegetarian", "jain": "Jain"}
SPICE_FILTERS = {"spicy": {"min_spice": 4}, "mild": {"max_spice": 2}}  # out of 5

# Only these place an order. "yes, but make it two" is an edit, not a yes.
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
    "order it",
    "yes order it",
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
}
# A plain no changes nothing, so it needs no model either. "no, make it two" is an edit.
NO = {
    *("no", "n", "nope", "nah", "no thanks", "no thank you", "not yet", "no not yet", "not now"),
    *("nahi", "nahin", "nahi chahiye", "rehne do", "nahi rehne do", "abhi nahi", "mat karo"),
    *("नहीं", "नही", "नहीं चाहिए", "रहने दो", "नहीं रहने दो", "अभी नहीं", "मत करो"),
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


def is_yes(message: str) -> bool:
    return _plain(message) in YES


def is_no(message: str) -> bool:
    return _plain(message) in NO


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


class State(TypedDict, total=False):
    # Kept for the whole conversation
    history: list[dict]  # {"role": "user" or "assistant", "text"}
    allergens: list[str]  # stated in chat; only ever grows
    limits: dict  # max_total, max_eta_minutes, diet; an order clears all but the diet
    # Set by one turn, answered by the next, and only the next
    offered: dict  # last turn's five below, moved aside while this turn runs
    pending: dict | None  # a previewed order waiting for yes
    pending_replace: dict | None  # an add_to_cart waiting for "empty the other cart?"
    pending_diet: dict | None  # a request against the diet asked for earlier: "after all?"
    again: dict | None  # an earlier order: "would you like it again?", or being added right now
    asked: bool  # we just asked a clarifying question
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
    must_name: bool  # a search found nothing, so a reply has to suggest one of those dishes
    usage: dict  # model name -> calls, input_tokens, output_tokens


@dataclass
class Turn:
    """What one turn needs but must not be saved with the conversation."""

    model: Model
    tools: McpTools
    specs: list[dict]  # the tools, as described to the model
    emit: Callable[[dict], None]


Run = Runtime[Turn]


def _say(state: State, runtime: Run, text: str) -> list[str]:
    """Send text to the user. Returns the reply so far."""
    reply = state.get("reply", [])
    runtime.context.emit({"type": "token", "text": ("\n\n" if reply else "") + text})
    return [*reply, text]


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


# --- route: read the message, then decide ---


async def begin(state: State) -> dict:
    """Disarm whatever last turn offered, before anything that can fail. A later "yes"
    must never answer an older question than the one just shown."""
    keys = ("pending", "pending_replace", "pending_diet", "again", "asked")
    return {"offered": {k: state.get(k) for k in keys}, **dict.fromkeys(keys)}


async def route(state: State, runtime: Run) -> dict:
    tools = runtime.context.tools
    message = state["message"]
    offered = state["offered"]
    pending, replace = offered["pending"], offered["pending_replace"]
    off_diet, again = offered.get("pending_diet"), offered.get("again")
    fresh: dict[str, Any] = {
        "pending": None,
        "pending_replace": None,
        "pending_diet": None,
        "again": None,
        "asked": False,
        "reply": [],
        "scratch": [],
        "rounds": 0,
        "changed": False,
        "seen": {},
        "must_name": False,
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
    if again and is_yes(message):
        return {**fresh, "cart": cart, "again": again, "next": "again"}
    if off_diet and is_yes(message):
        request = Request(**off_diet | {"agrees": True})
    else:
        names = {"user": "User", "assistant": "Genie"}
        earlier = [f"{names[m['role']]}: {m['text']}" for m in state.get("history", [])]
        request, used = await runtime.context.model.understand(
            prompts.UNDERSTAND.format(cart=_cart_line(cart)),
            prompts.CONVERSATION.format(earlier="\n".join(earlier) or "none", message=message),
        )
        fresh["usage"] = _add_usage({}, used)
        await _spot_restaurant_number(tools, request, message)
        if request.intent in ("set_quantity", "edit") and is_question(message):
            request.intent = "other"  # which can't change the cart

    stated = {a.strip().lower() for a in request.new_allergens if a.strip()}
    stated |= set(rules.mentioned_allergens(message))
    allergens = sorted({*state.get("allergens", []), *stated})

    limits = dict(state.get("limits", {}))
    max_total = request.max_total or rules.stated_limit(message)
    if max_total and max_total > 0:
        limits["max_total"] = max_total
    if request.max_eta_minutes and request.max_eta_minutes > 0:
        limits["max_eta_minutes"] = request.max_eta_minutes
    if request.diet and limits.get("diet") != "jain":  # Jain is the stricter one, so it stays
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

    if off_diet and request.agrees and not request.dishes:
        request.dishes = off_diet["dishes"]
        update["request"] = request.model_dump()
    if not removed and (dish := await _against_diet(tools, request, limits, allergens)):
        if not (off_diet and request.agrees):
            question = (
                f"You asked for {DIET_NAMES[limits['diet']]} food, so I've left out the {dish}. "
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
    decision = await _decide(runtime, request, message, offered, update)
    return {**update, **decision}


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
            reason = f"it isn't {DIET_NAMES[diet]}"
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
    tools, was_asked = runtime.context.tools, bool(offered["asked"])

    def ask(question: str) -> dict:
        return {"next": "finish", "asked": True, "reply": _say(update, runtime, question)}

    cart = update["cart"]
    intent = request.intent
    items = cart["items"]
    if intent in ("track", "cancel", "view_cart", "decline", "empty_cart"):
        if intent == "cancel" and offered["pending"]:
            intent = "decline"  # "cancel that" before it was ever placed
        return {"next": "manage", "request": {**update["request"], "intent": intent}}
    accepted = offered.get("again") if request.agrees else None  # "yes, and a coke"
    # With something in the cart, "the same" means that, not their last order.
    if accepted or request.repeat == "usual" or (request.repeat and not items):
        order = accepted or await _earlier_order(tools, request)
        if not order:
            where = f" from {request.restaurant}" if request.restaurant else ""
            return ask(f"I can't find an earlier order of yours{where}. What would you like?")
        dishes, restaurant = order["items"], order["restaurant_name"]
        if intent == "other" and not accepted:  # "what's my usual?"
            question = f"That's {_listed(dishes)} from {restaurant}. Would you like it again?"
            return {**ask(question), "again": order}
        names = " ".join(dish["name"].lower() for dish in dishes)
        others = [dish for dish in request.dishes if dish.lower() not in names]
        if len(dishes) == 1 and not others and (request.quantity or 1) > 1:
            order = {**order, "items": [{**dishes[0], "quantity": request.quantity}]}
        rest = {**update["request"], "intent": "order", "dishes": others, "repeat": None}
        return {"next": "again", "again": order, "request": rest}
    if intent == "checkout":
        return {"next": "checkout"}
    if intent == "other" and items and request.max_total:  # "my limit is 800 then"
        return {"next": "checkout", "changed": True}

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
            question = f"Happy to help. Would you like {before} again, or something else?"
            return {**ask(question), "again": order}
        return ask("Happy to help. Is there a dish or cuisine you're in the mood for?")
    if intent in ("order", "edit") and request.restaurant:
        name, allergens = request.restaurant, update["allergens"]
        restaurant_id, question = await _find_restaurant(tools, name, allergens)
        if question and not was_asked:
            return ask(question)
        return {"next": "look", "request": {**update["request"], "restaurant_id": restaurant_id}}
    return {"next": "look"}


def _narrowed(request: Request, message: str) -> bool:
    """Is there anything to choose by? The model sometimes says no although it noted a diet."""
    said = ("dishes", "cuisine", "restaurant", "spice", "diet", "max_total", "max_eta_minutes")
    if any(getattr(request, field) for field in said):
        return True
    return request.has_food_signal and not is_vague(message)


async def _find_restaurant(
    tools: McpTools, name: str, allergens: list[str]
) -> tuple[str | None, str | None]:
    """The id of the restaurant the user named, or a "did you mean" question."""
    result = await tools.call("search_restaurants", exclude_allergens=allergens, limit=30)
    nearby = {r["name"].lower(): r for r in result.data["restaurants"]}
    if exact := nearby.get(name.strip().lower()):
        return exact["id"], None
    named = await tools.call("search_restaurants", query=name)
    if named.data["restaurants"] or "closed" in (named.data["note"] or ""):
        return None, None
    closest = difflib.get_close_matches(name.strip().lower(), nearby, n=1, cutoff=0.6)
    if closest:
        return None, f"I couldn't find {name}. Did you mean {nearby[closest[0]]['name']}?"
    return None, None


# --- the model's turn ---


async def look(state: State, runtime: Run) -> dict:
    """Do the obvious first searches in code, so that the model can pick a dish straight away."""
    calls = [
        {"name": name, "args": args, "id": f"first-look-{number}"}
        for number, (name, args) in enumerate(_first_look(state["request"], state["cart"]))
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
        limits=json.dumps({**state["limits"], "allergies": state["allergens"]}),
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
    longest = limits.get("max_eta_minutes")
    return not (longest and dish["eta_minutes"] and dish["eta_minutes"] > longest)


def _looser(query: str | None) -> list[str]:
    """Close to what was asked: "egg fried rice" gives "fried rice", then "egg fried"."""
    words = (query or "").split()
    return [" ".join(words[1:]), " ".join(words[:-1])] if len(words) > 1 else []


def _nothing_fits(limits: dict) -> str:
    within = []
    if total := limits.get("max_total"):
        within.append(f"Rs {total}")
    if longest := limits.get("max_eta_minutes"):
        within.append(f"{longest} minutes")
    if not within:
        return "I couldn't find any dish that suits your diet and allergies."
    return (
        f"I couldn't find any dish within {' and '.join(within)} that suits your diet and "
        "allergies. Would a higher limit work for you?"
    )


async def _search(tools: McpTools, state: State, args: dict) -> ToolResult:
    """Search with the chat's limits attached, and real alternatives if nothing fits."""
    limits, allergens = state["limits"], state["allergens"]
    avoid = rules.parse_allergens(allergens)
    # What the user said, which every search must keep to.
    required: dict[str, Any] = {"exclude_allergens": allergens}
    if limits.get("diet"):
        required["veg_only"] = True
    if longest := limits.get("max_eta_minutes"):
        required["max_eta_minutes"] = longest
    if total := limits.get("max_total"):
        required["max_price"] = max(total // max(state["request"].get("quantity") or 1, 1), 1)
    args = {"limit": 8, **args, **required}

    async def suitable(**filters) -> ToolResult:
        result = await tools.call("search_restaurants", **filters)
        if result.ok:
            for hit in result.data["restaurants"]:
                dishes = [d for d in hit["matching_dishes"] if _suits(d, avoid, limits)]
                hit["matching_dishes"] = dishes
            hits = result.data["restaurants"]
            result.data["restaurants"] = [hit for hit in hits if hit["matching_dishes"]]
        return result

    result = await suitable(**args)
    if result.ok and not result.data["restaurants"] and not state["seen"]:
        # Give the model real dishes to suggest. With none, it makes one up.
        for query in [*_looser(args.get("query")), None]:
            wider = await suitable(**required, query=query, limit=8)
            if wider.ok and wider.data["restaurants"]:
                result.data["available_instead"] = wider.data["restaurants"]
                return result
        return ToolResult(code="NOTHING_FITS", message=_nothing_fits(limits))
    return result


def _names(result: ToolResult) -> dict[str, str]:
    """The dishes a search or menu showed: id to name."""
    data = result.data or {}
    hits = [*data.get("restaurants", []), *data.get("available_instead", [])]
    dishes = [*data.get("dishes", []), *(d for hit in hits for d in hit["matching_dishes"])]
    return {dish["id"]: dish["name"] for dish in dishes}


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
            dishes = result.data["dishes"]
            result.data["dishes"] = [d for d in dishes if _suits(d, avoid, limits)]
            result.data["hidden_count"] += len(dishes) - len(result.data["dishes"])
        return result

    if name == "add_to_cart":
        args["exclude_allergens"] = allergens
        args["max_total"] = limits.get("max_total")
        args.pop("replace_cart", None)  # only the user can agree to empty a cart
        dish_id = str(args.get("dish_id", "")).upper()
        in_cart = {i["dish_id"] for i in state["cart"]["items"]}
        removing = args.get("mode") == "set" and args.get("quantity") == 0
        diet = limits.get("diet")
        if diet and not removing and dish_id not in {*state["seen"], *in_cart}:
            return ToolResult(
                code="DIET_BLOCKED",
                message=f"The user asked for {DIET_NAMES[diet]} food. Add a dish from your search "
                "results.",
            )
    return await tools.call(name, **args)


def _check_reply(words: str, changed: bool, to_name: dict[str, str]) -> ToolResult:
    """Whether the user may see this reply. If not, the model is told why and tries again."""
    if claims_a_change(words) and not changed:
        return ToolResult(
            code="NOTHING_CHANGED",
            message="You haven't changed the cart, so don't say you have. Call add_to_cart if the "
            "user asked for this dish, or reply differently.",
        )
    names = {name.split(" (")[0].lower() for name in to_name.values()}
    if names and not any(name in words.lower() for name in names):
        return ToolResult(
            code="NO_DISH_NAMED",
            message="Suggest one dish from the results, with its name and restaurant.",
        )
    return ToolResult(data={})


async def call_tools(state: State, runtime: Run) -> dict:
    """Run the model's tool calls. The turn moves on once it has replied and all of them worked."""
    scratch = list(state["scratch"])
    seen = dict(state["seen"])
    cart = state["cart"]
    changed = state["changed"]
    must_name = state["must_name"]
    update: dict[str, Any] = {"next": "agent"}
    replies: list[str] = []
    finished = True
    for call in scratch[-1].tool_calls:
        name, args = call["name"], dict(call["args"])
        words = str(args.pop("text" if name == "reply" else "say", None) or "").strip()
        if name == "reply":
            # A reply without a dish is better than none, so don't insist to the end.
            insist = must_name and not changed and state["rounds"] < MAX_ROUNDS - 1
            result = _check_reply(words, changed, seen if insist else {})
        else:
            now = state | {"cart": cart, "seen": seen}
            result = await _model_call(now, runtime, name, args)
            seen |= _names(result)
            must_name = must_name or bool((result.data or {}).get("available_instead"))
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
        if result.code == "NOTHING_FITS" and update["next"] == "agent":
            # Searching again can't help, so tell the user instead of asking the model.
            update |= {"reply": _say(state, runtime, result.message), "next": "checkout"}

        if result.ok and name in ("reply", "add_to_cart"):
            replies += [words] if words and words not in replies else []
        else:
            finished = False
        scratch.append(ToolMessage(content=result.for_model(), tool_call_id=call["id"], name=name))

    if update["next"] == "agent":
        if finished and replies:
            update |= {"reply": _say(state, runtime, " ".join(replies)), "next": "checkout"}
        elif state["rounds"] >= MAX_ROUNDS:
            sorry = "Sorry, I couldn't work that out. Could you put it another way?"
            update |= {"reply": _say(state, runtime, sorry), "next": "checkout"}
    return {
        "scratch": scratch,
        "seen": seen,
        "must_name": must_name,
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
        max_total=state["limits"].get("max_total"),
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


async def repeat_order(state: State, runtime: Run) -> dict:
    """Put an earlier order in the cart. The server checks every dish again, as it always does."""
    tools, order, cart = runtime.context.tools, state["again"], state["cart"]
    allergens, limits = state.get("allergens", []), state.get("limits", {})
    left_out: list[str] = []
    for item in order["items"]:
        result = await tools.call(
            "add_to_cart",
            dish_id=item["dish_id"],
            quantity=item["quantity"],
            mode="set",  # so that asking twice doesn't double it
            replace_cart=order.get("replace_cart"),
            exclude_allergens=allergens,
            max_total=limits.get("max_total"),
        )
        if result.code == "DIFFERENT_RESTAURANT":
            question = (
                f"Your cart has dishes from {cart['restaurant_name']}. Should I empty it and add "
                f"{_listed(order['items'])} from {order['restaurant_name']} instead?"
            )
            reply = _say(state, runtime, question)
            return {"again": {**order, "replace_cart": True}, "reply": reply, "next": "finish"}
        if result.ok:
            cart = result.data
        elif result.message not in left_out:
            left_out.append(result.message)
    runtime.context.emit({"type": "cart"})
    cart, removed = await _drop_unsafe(tools, runtime, cart, allergens, limits.get("diet"))
    left_out += removed

    update = {"again": None, "cart": cart, "changed": True}
    if not {i["dish_id"] for i in cart["items"]} & {i["dish_id"] for i in order["items"]}:
        reply = _say(state, runtime, " ".join([*left_out, "What would you like instead?"]))
        return {**update, "asked": True, "reply": reply, "next": "finish"}
    reply = _say(state, runtime, " ".join(["Here it is again.", *left_out]))
    more = state["request"].get("dishes")
    return {**update, "reply": reply, "next": "look" if more else "checkout"}


async def replace_cart(state: State, runtime: Run) -> dict:
    """The user agreed to empty the other restaurant's cart."""
    latest = {
        "exclude_allergens": state.get("allergens", []),
        "max_total": state.get("limits", {}).get("max_total"),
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

    result = await tools.call("preview_order", max_total=state.get("limits", {}).get("max_total"))
    if not result.ok:
        hint = " Or tell me a higher limit." if result.code == "OVER_MAX_TOTAL" else ""
        return {"reply": _say(state, runtime, result.message + hint)}
    preview = result.data
    items = _listed(preview["items"])
    lines = [
        f"From {preview['restaurant_name']}: {items}. Total Rs {preview['total']}, "
        f"about {preview['eta_minutes']} minutes, to {preview['address']}."
    ]
    longest = state.get("limits", {}).get("max_eta_minutes")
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
            f"Order #{order['order_id']} is placed: Rs {order['total']}, about "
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
        "again": repeat_order,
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
    graph.add_conditional_edges(
        "route",
        chosen,
        ["look", "quantity", "replace", "again", "checkout", "confirm", "manage", "finish"],
    )
    graph.add_conditional_edges("again", chosen, ["look", "checkout", "finish"])
    graph.add_conditional_edges("look", chosen, ["agent", "checkout"])
    graph.add_edge("agent", "tools")
    graph.add_conditional_edges("tools", chosen, ["agent", "checkout", "finish"])
    for name in ("quantity", "replace"):
        graph.add_conditional_edges(name, chosen, ["checkout", "finish"])
    graph.add_conditional_edges("confirm", chosen, ["checkout", "finish"])
    graph.add_edge("checkout", "finish")
    graph.add_edge("manage", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
