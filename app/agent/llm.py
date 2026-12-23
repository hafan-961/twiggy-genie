"""The language model behind Genie. Tests replace it with a scripted one."""

from collections.abc import Callable
from typing import Literal, Protocol

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field


class Request(BaseModel):
    """What the latest message asks for. Code decides what to do with it."""

    intent: Literal[
        "order",  # wants food, or asks what is available
        "set_quantity",  # only changes how many: "make it two"
        "edit",  # any other cart change: swap, remove, add a side
        "checkout",  # wants to order what is already in the cart
        "view_cart",
        "track",
        "cancel",
        "decline",  # says no to what was just proposed
        "other",
    ]
    has_food_signal: bool = Field(
        description="False only if nothing narrows the choice, as in 'something nice' or "
        "'I'm hungry'. A taste ('spicy'), a meal ('dinner'), a diet or a limit narrows it."
    )
    dish: str | None = Field(None, description="Dish or food asked for, e.g. 'chicken biryani'")
    cuisine: str | None = None
    restaurant: str | None = Field(None, description="Restaurant named by the user")
    quantity: int | None = Field(None, description="'for two' and 'make it two' are 2")
    max_total: int | None = Field(None, description="Rupee limit for the order")
    max_eta_minutes: int | None = None
    diet: Literal["veg", "jain"] | None = Field(
        None, description="Only if the user asks for vegetarian or Jain food"
    )
    new_allergens: list[str] = Field(
        default_factory=list, description="Allergies or foods to avoid stated in this message"
    )
    refers_to: str | None = Field(None, description="The cart item that is meant, by name")
    unclear_reference: bool = Field(
        False, description="True if 'it' or 'that' could mean more than one thing, or nothing"
    )
    order_id: int | None = None


class Model(Protocol):
    name: str

    async def understand(self, system: str, messages: list[BaseMessage]) -> tuple[Request, dict]:
        """Return the request and the tokens used."""

    async def respond(
        self, messages: list[BaseMessage], tools: list[dict], on_text: Callable[[str], None]
    ) -> AIMessage:
        """Reply or call tools, streaming any text to on_text."""


class GeminiModel:
    def __init__(self, api_key: str, model: str):
        self.name = model
        self._chat = ChatGoogleGenerativeAI(
            model=model,
            google_api_key=api_key,
            thinking_level="low",
            timeout=30,
            max_retries=4,  # the free tier often answers "high demand" for a moment
        )

    async def understand(self, system: str, messages: list[BaseMessage]) -> tuple[Request, dict]:
        structured = self._chat.with_structured_output(Request, include_raw=True)
        result = await structured.ainvoke([SystemMessage(system), *messages])
        if result["parsed"] is None:
            raise ValueError(f"The model's answer did not parse: {result['parsing_error']}")
        return result["parsed"], dict(result["raw"].usage_metadata or {})

    async def respond(
        self, messages: list[BaseMessage], tools: list[dict], on_text: Callable[[str], None]
    ) -> AIMessage:
        chat = self._chat.bind_tools(tools) if tools else self._chat
        full = None
        async for chunk in chat.astream(messages):
            full = chunk if full is None else full + chunk
            if text := str(chunk.text):
                on_text(text)
        if full is None:
            raise ValueError("The model returned nothing")
        return full
