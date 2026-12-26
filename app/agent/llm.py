"""The language models behind Genie. Tests replace them with a scripted one.

Each class talks to one service. Choosing between them is fallback.py's job.
"""

import json
from typing import Any, Literal, Protocol

import httpx
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    convert_to_openai_messages,
)
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from app.core.schemas import CUISINES

# For one request. By then FallbackModel has long asked others too. Google allows no less than 10.
GIVE_UP_SECONDS = 12


class Request(BaseModel):
    """What the latest message asks for. Leave out anything it doesn't say."""

    language: Literal["English", "Hinglish", "Hindi"] = Field(
        "English",
        description="Of the latest message only. Hinglish is Hindi in English letters. The name "
        "of an Indian dish doesn't make a message Hinglish",
    )
    intent: Literal[
        "order",
        "menu",
        "suggest",
        "more",
        "restaurants",
        "set_quantity",
        "edit",
        "empty_cart",
        "checkout",
        "view_cart",
        "track",
        "cancel",
        "decline",
        "unclear",
        "other",
    ] = Field(
        description="order: asks for food, as in 'get me a dosa', 'I want biryani' or 'two idlis'. "
        "menu: wants to see dishes or a menu, as in 'show me biryani' or 'do you have dosa?'. "
        "suggest: wants help to choose, as in 'what do you recommend?' or 'suggest something'. "
        "more: wants to see other dishes than those Genie just showed, as in 'anything else?'. "
        "restaurants: wants to see restaurants, not dishes, as in 'list all restaurants'. "
        "set_quantity: only changes how many, as in 'make it two'. "
        "edit: any other change to the cart: swap, remove, 'add a coke as well'. "
        "empty_cart: asks to remove everything from the cart. "
        "checkout: wants to order what is already in the cart. "
        "view_cart: only wants to see the cart. "
        "track, cancel: about an order that was already placed. "
        "decline: only says no to what Genie just proposed. "
        "unclear: random letters, or words that make no sense here. "
        "other: anything else, such as a question about a dish, a price or the delivery time"
    )
    agrees: bool = Field(
        False,
        description="True if the message says yes to what Genie just proposed, even if it also "
        "asks for more",
    )
    has_food_signal: bool = Field(
        description="False only if nothing narrows the choice, as in 'something good' or "
        "'I'm hungry'. A taste ('spicy'), a meal ('dinner'), a diet or a limit narrows it. True "
        "if they leave the choice to Genie: 'you choose', 'surprise me'"
    )
    repeat: Literal["usual", "last"] | None = Field(
        None,
        description="Set if they want, or ask about, what they ordered before. usual: what they "
        "usually or always have. last: the same as last time. Not for more of what is in the cart "
        "now. List in dishes only what they want besides it",
    )
    dishes: list[str] = Field(
        default_factory=list,
        description="Dishes or ingredients to look for on menus, one entry each, in the singular: "
        "'chicken biryani', 'paneer'. Not a meal ('lunch'), a taste or a diet",
    )
    cuisine: str | None = Field(
        None,
        description=f"One of: {', '.join(CUISINES)}. 'Healthy' covers light food and 'Desserts' "
        "anything sweet. If the user asks for another cuisine, give that name. Don't take it from "
        "a restaurant's name",
    )
    spice: Literal["spicy", "mild"] | None = Field(None, description="Only if the user says so")
    restaurant: str | None = Field(
        None,
        description="Restaurant named by the user, with the number that is part of its name: "
        "'Tandoor Point 12'. Not a description, such as 'the best rated one'",
    )
    quantity: int | None = Field(None, description="'for two' and 'make it two' are 2")
    max_total: int | None = Field(
        None, description="Rupee limit for the order, not the number in a restaurant's name"
    )
    max_eta_minutes: int | None = None
    diet: Literal["veg", "jain", "nonveg"] | None = Field(
        None,
        description="Only if they want nothing but vegetarian, Jain or non-veg food: 'I'm "
        "vegetarian', 'something veg', 'jain food', 'some non veg'. Not if it is just part of, or "
        "follows from, a dish's name: 'veg momos', 'chicken biryani'",
    )
    new_allergens: list[str] = Field(
        default_factory=list,
        description="Allergies or foods to avoid stated in this message. A question such as "
        "'does it have nuts?' states none",
    )
    refers_to: str | None = Field(None, description="The cart item that is meant, by name")
    unclear_reference: bool = Field(
        False, description="True if 'it' or 'that' could mean more than one thing, or nothing"
    )
    order_id: int | None = None


# One call's tokens: {"model", "input_tokens", "output_tokens"}
Usage = dict[str, Any]


class Model(Protocol):
    name: str

    async def understand(self, system: str, conversation: str) -> tuple[Request, Usage]:
        """Read the latest message."""

    async def act(self, messages: list[BaseMessage], tools: list[dict]) -> tuple[AIMessage, Usage]:
        """Choose the next tool calls. Talking to the user is one of the tools, but plain text
        is fine too."""


class GeminiModel:
    def __init__(self, api_key: str, model: str):
        self.name = model
        self._chat = ChatGoogleGenerativeAI(
            model=model,
            google_api_key=api_key,
            thinking_level="minimal",  # the fastest; code makes the decisions that need care
            timeout=GIVE_UP_SECONDS,
            max_retries=1,  # one attempt: if it fails, FallbackModel decides what's next
        )

    def _usage(self, message: AIMessage) -> Usage:
        used = message.usage_metadata or {}
        return {
            "model": self.name,
            "input_tokens": used.get("input_tokens", 0),
            "output_tokens": used.get("output_tokens", 0),
        }

    async def understand(self, system: str, conversation: str) -> tuple[Request, Usage]:
        structured = self._chat.with_structured_output(Request, include_raw=True)
        result = await structured.ainvoke([SystemMessage(system), HumanMessage(conversation)])
        if result["parsed"] is None:
            raise ValueError(f"The model's answer did not parse: {result['parsing_error']}")
        return result["parsed"], self._usage(result["raw"])

    async def act(self, messages: list[BaseMessage], tools: list[dict]) -> tuple[AIMessage, Usage]:
        answer = await self._chat.bind_tools(tools, tool_choice="any").ainvoke(messages)
        return _checked(answer), self._usage(answer)


def _checked(answer: AIMessage) -> AIMessage:
    if not (answer.tool_calls or str(answer.text).strip()):
        raise ValueError("The model returned nothing")
    return answer


def _strict(schema: dict) -> dict:
    """The schema as strict mode wants it: every field required, so "not said" is null."""
    fields = {
        name: {key: value for key, value in field.items() if key not in ("default", "title")}
        for name, field in schema["properties"].items()
    }
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


class OpenAIStyleModel:
    """Any service with OpenAI's chat completions API, such as Groq or OpenRouter."""

    def __init__(
        self, base_url: str, api_key: str, model: str, options: dict, explains: bool = False
    ):
        """`explains`: the service only holds the answer to the schema, and doesn't show it to the
        model. So we do, or it has to guess what the fields mean."""
        self.name = model
        self._explains = explains
        self._options = options
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=GIVE_UP_SECONDS,
        )

    async def _ask(self, messages: list[BaseMessage], **options) -> tuple[dict, Usage]:
        # Another service may have written the earlier tool calls. Keep only what all of them share.
        plain = [
            AIMessage(str(m.text), tool_calls=m.tool_calls) if isinstance(m, AIMessage) else m
            for m in messages
        ]
        body = {
            "model": self.name,
            "messages": convert_to_openai_messages(plain, text_format="string"),
            **self._options,
            **options,
        }
        response = await self._http.post("chat/completions", json=body)
        response.raise_for_status()
        answer = response.json()
        used = answer.get("usage") or {}
        return answer["choices"][0]["message"], {
            "model": self.name,
            "input_tokens": used.get("prompt_tokens", 0),
            "output_tokens": used.get("completion_tokens", 0),
        }

    async def understand(self, system: str, conversation: str) -> tuple[Request, Usage]:
        schema = {
            "name": "request",
            "strict": True,
            "schema": _strict(Request.model_json_schema()),
        }
        if self._explains:
            fields = json.dumps(schema["schema"], ensure_ascii=False)
            system = f"{system}\n\nAnswer with JSON that fits this schema:\n{fields}"
        answer, usage = await self._ask(
            [SystemMessage(system), HumanMessage(conversation)],
            response_format={"type": "json_schema", "json_schema": schema},
        )
        return Request.model_validate_json(answer["content"]), usage

    async def act(self, messages: list[BaseMessage], tools: list[dict]) -> tuple[AIMessage, Usage]:
        # Not forced to use a tool: Groq returns an error if the model then writes text instead.
        # Genie takes plain text as a reply.
        answer, usage = await self._ask(messages, tools=tools)
        calls = [
            {
                "id": call["id"],
                "name": call["function"]["name"],
                "args": json.loads(call["function"]["arguments"] or "{}"),
            }
            for call in answer.get("tool_calls") or []
        ]
        return _checked(AIMessage(answer.get("content") or "", tool_calls=calls)), usage
