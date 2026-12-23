"""One chat turn as a LangGraph graph (docs/plan.md, section 7).

The model reads the message and picks dishes. Code decides whether to ask or act,
what counts as "yes", and when place_order is called.

    begin ─► route ─┬─► ask / confirm / manage / quantity / replace
           └─► agent ⇄ tools
                  └─► checkout (preview, then wait for yes) ─► finish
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
from app.agent.llm import Model, Request
from app.agent.tools import MODEL_TOOLS, McpTools, ToolResult
from app.core import rules

MAX_ROUNDS = 5
HISTORY_KEPT = 16
DIET_NAMES = {"veg": "vegetarian", "jain": "Jain"}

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
}


def is_yes(message: str) -> bool:
    return " ".join(re.sub(r"[^a-z]+", " ", message.lower()).split()) in YES


class State(TypedDict, total=False):
    # Kept for the whole conversation
    history: list[dict]  # {"role": "user" or "assistant", "text"}
    allergens: list[str]  # stated in chat; only ever grows
    limits: dict  # max_total, max_eta_minutes, diet; cleared once ordered
    # Set by one turn, answered by the next, and only the next
    offered: dict  # last turn's three below, moved aside while this turn runs
    pending: dict | None  # a previewed order waiting for yes
    pending_replace: dict | None  # an add_to_cart waiting for "empty the other cart?"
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
    usage: dict


@dataclass
class Turn:
    """What one turn needs but must not be saved with the conversation."""

    model: Model
    tools: McpTools
    emit: Callable[[dict], None]


Run = Runtime[Turn]


def _say(state: State, runtime: Run, text: str) -> list[str]:
    """Send text to the user. Returns the reply so far."""
    reply = state.get("reply", [])
    runtime.context.emit({"type": "token", "text": ("\n\n" if reply else "") + text})
    return [*reply, text]


def _add_usage(total: dict, used: dict) -> dict:
    keys = ("input_tokens", "output_tokens")
    return {
        "model_calls": total.get("model_calls", 0) + 1,
        **{key: total.get(key, 0) + used.get(key, 0) for key in keys},
    }


def _past(state: State) -> list[BaseMessage]:
    kinds = {"user": HumanMessage, "assistant": AIMessage}
    return [kinds[m["role"]](m["text"]) for m in state.get("history", [])]


def _cart_line(cart: dict) -> str:
    if not cart.get("items"):
        return "empty"
    items = ", ".join(f"{i['quantity']} x {i['name']} ({i['dish_id']})" for i in cart["items"])
    return f"{items} from {cart['restaurant_name']}, Rs {cart['total']}"


# --- route: read the message, then decide ---


async def begin(state: State) -> dict:
    """Disarm whatever last turn offered, before anything that can fail. A later "yes"
    must never answer an older question than the one just shown."""
    keys = ("pending", "pending_replace", "asked")
    return {"offered": {k: state.get(k) for k in keys}, **dict.fromkeys(keys)}


async def route(state: State, runtime: Run) -> dict:
    tools = runtime.context.tools
    message = state["message"]
    offered = state["offered"]
    pending, replace = offered["pending"], offered["pending_replace"]
    was_asked = bool(offered["asked"])
    fresh: dict[str, Any] = {
        "pending": None,
        "pending_replace": None,
        "asked": False,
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
    system = prompts.UNDERSTAND.format(cart=_cart_line(cart))
    request, used = await runtime.context.model.understand(
        system, [*_past(state), HumanMessage(message)]
    )
    fresh["usage"] = _add_usage({}, used)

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
        limits["diet"] = request.diet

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
    return {**update, **await _decide(runtime, request, was_asked, bool(pending), update)}


def _diet_allows(diet: str | None, dish: dict) -> bool:
    """A diet asked for in chat. The profile's own diet is enforced by the server."""
    return diet is None or rules.diet_allows(diet, dish["veg_type"], dish["jain_friendly"])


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


async def _decide(
    runtime: Run, request: Request, was_asked: bool, pending: bool, update: dict
) -> dict:
    """Ask one question, or act. `update` is what this turn knows so far."""

    def ask(question: str) -> dict:
        return {"next": "finish", "asked": True, "reply": _say(update, runtime, question)}

    cart = update["cart"]
    intent = request.intent
    items = cart["items"]
    if intent in ("track", "cancel", "view_cart") or (intent == "decline" and pending):
        if intent == "cancel" and pending:
            intent = "decline"  # "cancel that" before it was ever placed
        return {"next": "manage", "request": {**update["request"], "intent": intent}}
    if intent == "checkout":
        return {"next": "checkout"}

    if intent in ("set_quantity", "edit"):
        if not items and not request.dish and not was_asked:
            return ask("Your cart is empty, so there's nothing to change yet. What would you like?")
        if request.unclear_reference and len(items) > 1 and not was_asked:
            return ask(f"Which one do you mean: {' or '.join(i['name'] for i in items)}?")
    if intent == "set_quantity" and items and request.quantity is not None:
        wanted = (request.refers_to or request.dish or "").lower()
        matches = [i for i in items if wanted and wanted in i["name"].lower()]
        if len(items) == 1 or len(matches) == 1:
            target = (matches or items)[0]["dish_id"]
            return {"next": "quantity", "request": {**update["request"], "refers_to": target}}
        if not was_asked:
            return ask(f"Which one: {' or '.join(i['name'] for i in items)}?")

    if intent == "order":
        vague = not (request.has_food_signal or request.dish or request.cuisine)
        if vague and not request.restaurant and not was_asked:
            return ask("Happy to help. Is there a dish or cuisine you're in the mood for?")
        if request.restaurant and not was_asked:
            name = request.restaurant
            question = await _unknown_restaurant(runtime.context.tools, name, update["allergens"])
            if question:
                return ask(question)
    return {"next": "agent"}


async def _unknown_restaurant(tools: McpTools, name: str, allergens: list[str]) -> str | None:
    """A "did you mean" question if the named restaurant doesn't exist here."""
    result = await tools.call("search_restaurants", exclude_allergens=allergens, limit=30)
    names = {r["name"].lower(): r["name"] for r in result.data["restaurants"]}
    if name.strip().lower() in names:
        return None
    named = await tools.call("search_restaurants", query=name)
    if named.data["restaurants"] or "closed" in (named.data["note"] or ""):
        return None
    closest = difflib.get_close_matches(name.strip().lower(), names, n=1, cutoff=0.6)
    if closest:
        return f"I couldn't find {name}. Did you mean {names[closest[0]]}?"
    return None


# --- the model's turn ---


async def agent(state: State, runtime: Run) -> dict:
    rounds = state.get("rounds", 0) + 1
    system = prompts.ACT.format(
        request=json.dumps({k: v for k, v in state["request"].items() if v not in (None, [])}),
        cart=_cart_line(state["cart"]),
        limits=json.dumps({**state["limits"], "allergies": state["allergens"]}),
    )
    messages = [
        SystemMessage(system),
        *_past(state),
        HumanMessage(state["message"]),
        *state["scratch"],
    ]
    # The last round gets no tools, so the model has to answer.
    specs = await runtime.context.tools.specs() if rounds < MAX_ROUNDS else []

    started = False

    def on_text(text: str) -> None:
        nonlocal started
        if not started and state["reply"]:
            text = "\n\n" + text
        started = True
        runtime.context.emit({"type": "token", "text": text})

    answer = await runtime.context.model.respond(messages, specs, on_text)
    reply = state["reply"]
    if text := str(answer.text).strip():
        reply = [*reply, text]
    return {
        "scratch": [*state["scratch"], answer],
        "rounds": rounds,
        "reply": reply,
        "usage": _add_usage(state["usage"], answer.usage_metadata or {}),
        "next": "tools" if answer.tool_calls and specs else "checkout",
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
    if name not in MODEL_TOOLS:
        return ToolResult(code="NOT_ALLOWED", message=f"You can't call {name}.")

    if name == "search_restaurants":
        return await _search(tools, state, args)

    if name == "get_menu":
        result = await tools.call(name, **args)
        if result.ok:
            avoid = rules.parse_allergens(allergens)
            result.data["dishes"] = [d for d in result.data["dishes"] if _suits(d, avoid, limits)]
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


async def call_tools(state: State, runtime: Run) -> dict:
    scratch = list(state["scratch"])
    seen = dict(state["seen"])
    cart = state["cart"]
    update: dict[str, Any] = {"next": "agent"}
    for call in scratch[-1].tool_calls:
        args = dict(call["args"])
        now = state | {"cart": cart, "seen": seen}
        result = await _model_call(now, runtime, call["name"], args)
        seen |= _names(result)
        if result.ok and call["name"] == "add_to_cart":
            cart = result.data
            runtime.context.emit({"type": "cart"})
            update["changed"] = True
        if result.code == "DIFFERENT_RESTAURANT" and not update.get("pending_replace"):
            dish = seen.get(args.get("dish_id"), "that dish")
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
        scratch.append(
            ToolMessage(content=result.for_model(), tool_call_id=call["id"], name=call["name"])
        )
    return {"scratch": scratch, "seen": seen, "cart": cart, **update}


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


async def replace_cart(state: State, runtime: Run) -> dict:
    """The user agreed to empty the other restaurant's cart."""
    result = await runtime.context.tools.call(
        "add_to_cart", **state["pending_replace"], replace_cart=True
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
    cart = (await tools.call("view_cart")).data
    if not cart["items"]:
        text = "Your cart is empty. What would you like?"
        return {"cart": cart, "reply": _say(state, runtime, text)}

    result = await tools.call("preview_order", max_total=state.get("limits", {}).get("max_total"))
    if not result.ok:
        return {"cart": cart, "reply": _say(state, runtime, result.message)}
    preview = result.data
    items = ", ".join(f"{i['quantity']} x {i['name']}" for i in preview["items"])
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
        "budget": cart["limits"]["default_budget"],
    }
    return {"cart": cart, "pending": pending, "reply": _say(state, runtime, "\n".join(lines))}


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
            "limits": {},
            "reply": _say(state, runtime, text),
            "next": "finish",
        }
    if result.code in ("CONFIRMATION_EXPIRED", "CART_CHANGED"):
        reply = _say(state, runtime, "Your cart or the preview changed, so here it is again.")
        return {"pending": None, "changed": True, "reply": reply, "next": "checkout"}
    return {"pending": None, "reply": _say(state, runtime, result.message), "next": "finish"}


def _order_text(order: dict) -> str:
    text = f"Order #{order['order_id']} from {order['restaurant_name']} is {order['status']}."
    if order["status"] not in ("DELIVERED", "CANCELLED"):
        text += f" {order['status_note']}"
    return text


async def manage(state: State, runtime: Run) -> dict:
    """Track, cancel, show the cart, or drop a preview the user turned down."""
    tools = runtime.context.tools
    intent, order_id = state["request"]["intent"], state["request"].get("order_id")
    if intent == "decline":
        text = "Okay, I haven't placed anything. Your cart is still there if you want changes."
    elif intent == "view_cart":
        cart = state["cart"]
        text = f"Your cart: {_cart_line(cart)}." if cart["items"] else "Your cart is empty."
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
        "agent": agent,
        "tools": call_tools,
        "quantity": set_quantity,
        "replace": replace_cart,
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
        ["agent", "quantity", "replace", "checkout", "confirm", "manage", "finish"],
    )
    graph.add_conditional_edges("agent", chosen, ["tools", "checkout"])
    graph.add_conditional_edges("tools", chosen, ["agent", "checkout", "finish"])
    for name in ("quantity", "replace"):
        graph.add_conditional_edges(name, chosen, ["checkout", "finish"])
    graph.add_conditional_edges("confirm", chosen, ["checkout", "finish"])
    graph.add_edge("checkout", "finish")
    graph.add_edge("manage", "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
