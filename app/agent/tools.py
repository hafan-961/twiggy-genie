"""Genie's MCP client. It calls this service's own /mcp with the user's token, exactly as
any other assistant would, and reports each call for the tool trace."""

import json
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from app.core.schemas import LONGEST_QUERY

# Any localhost address passes the server's Host check; no socket is opened.
MCP_URL = "http://localhost:8010/mcp"

# The model never gets place_order, preview_order or cancel_order: code calls those.
MODEL_TOOLS = ("search_restaurants", "get_menu", "add_to_cart")
# Code fills these in, so the model isn't offered them.
HIDDEN_ARGUMENTS = ("exclude_allergens", "jain_only", "max_total", "hold_to_limit")
# Two additions of Genie's own, which never reach the server. The model answers only in tool
# calls, so talking is a tool too, and code can check what it says.
REPLY = {
    "type": "function",
    "function": {
        "name": "reply",
        "description": "Answer the user without touching the cart: a question, or a suggestion "
        "they have to agree to first. This ends your turn.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "One to three short sentences"}
            },
            "required": ["text"],
        },
    },
}
# On add_to_cart. Acting and answering in one go saves asking the model again for the words.
SAY = {
    "type": "string",
    "description": "Your reply to the user, in one or two short sentences: what you chose and why. "
    "Always give it, unless you still have another tool to call after this one",
}
# Left out of what the model reads. It doesn't need them to choose, and shorter is faster.
NOT_FOR_MODEL = {
    *("city", "open_hours", "is_open", "price_band", "prep_minutes"),
    *("line_total", "limits", "requires"),  # of a cart
}


@dataclass
class ToolResult:
    data: dict | None = None
    code: str | None = None  # set when the server refused
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.code is None

    def for_model(self) -> str:
        if not self.ok:
            return f"{self.code}: {self.message}"
        return as_text(self.data)


def as_text(data: dict) -> str:
    """What the model reads of a tool's answer."""
    return json.dumps(_brief(data), ensure_ascii=False, separators=(",", ":"))


def _brief(value):
    if isinstance(value, dict):
        return {k: _brief(v) for k, v in value.items() if k not in NOT_FOR_MODEL}
    return [_brief(v) for v in value] if isinstance(value, list) else value


def summarize(tool: str, data: dict) -> str:
    """One line for the tool trace."""
    if tool == "search_restaurants":
        names = ", ".join(r["name"] for r in data["restaurants"][:3])
        return f"{len(data['restaurants'])} restaurants: {names}" if names else data["note"]
    if tool == "get_menu":
        return f"{len(data['dishes'])} dishes, {data['hidden_count']} hidden for you"
    if tool in ("add_to_cart", "view_cart"):
        count = sum(item["quantity"] for item in data["items"])
        return f"{count} item(s) in cart, Rs {data['total']}"
    if tool == "preview_order":
        return f"Rs {data['total']}, about {data['eta_minutes']} min"
    return f"Order #{data['order_id']}: {data['status']}"


class McpTools:
    def __init__(self, session: ClientSession, emit: Callable[[dict], None]):
        self._session = session
        self._emit = emit
        self._calls = 0

    async def specs(self) -> list[dict]:
        """The model's tools, described by the server itself. The same for every user."""
        specs = [REPLY]
        for tool in (await self._session.list_tools()).tools:
            if tool.name not in MODEL_TOOLS:
                continue
            schema = dict(tool.inputSchema)
            schema["properties"] = {
                name: value
                for name, value in schema.get("properties", {}).items()
                if name not in HIDDEN_ARGUMENTS
            }
            if tool.name == "add_to_cart":
                schema["properties"]["say"] = SAY
            function = {
                "name": tool.name,
                "description": tool.description,
                "parameters": schema,
            }
            specs.append({"type": "function", "function": function})
        return specs

    async def call(self, tool: str, **arguments) -> ToolResult:
        arguments = {k: v for k, v in arguments.items() if v not in (None, [])}
        if tool == "search_restaurants" and isinstance(arguments.get("query"), str):
            arguments["query"] = arguments["query"][:LONGEST_QUERY]  # a model may ramble
        self._calls += 1
        event = {"type": "tool", "id": self._calls, "name": tool, "args": arguments}
        self._emit({**event, "status": "running"})
        started = time.monotonic()
        # The session's own call_tool would check the answer against its schema again. The
        # server just did that, and it took an extra request and half of a turn's CPU time.
        params = types.CallToolRequestParams(name=tool, arguments=arguments)
        response = await self._session.send_request(
            types.ClientRequest(types.CallToolRequest(params=params)), types.CallToolResult
        )
        event["ms"] = round((time.monotonic() - started) * 1000)
        if response.isError:
            text = response.content[0].text
            code, _, message = text.partition(": ")
            self._emit({**event, "status": "error", "summary": text})
            return ToolResult(code=code, message=message)
        data = response.structuredContent
        self._emit({**event, "status": "done", "summary": summarize(tool, data)})
        return ToolResult(data=data)


@asynccontextmanager
async def connect(mcp_app, token: str, emit: Callable[[dict], None]) -> AsyncIterator[McpTools]:
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=mcp_app),
            headers={"Authorization": f"Bearer {token}"},
        ) as http,
        streamable_http_client(MCP_URL, http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield McpTools(session, emit)
