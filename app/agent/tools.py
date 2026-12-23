"""Genie's MCP client. It calls this service's own /mcp with the user's token, exactly as
any other assistant would, and reports each call for the tool trace."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

# Any localhost address passes the server's Host check; no socket is opened.
MCP_URL = "http://localhost:8010/mcp"

# The model never gets place_order, preview_order or cancel_order: code calls those.
MODEL_TOOLS = ("search_restaurants", "get_menu", "add_to_cart", "view_cart")
# Code fills these in, so the model isn't offered them.
HIDDEN_ARGUMENTS = ("exclude_allergens", "max_total", "replace_cart")


@dataclass
class ToolResult:
    data: dict | None = None
    code: str | None = None  # set when the server refused
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.code is None

    def for_model(self) -> str:
        return json.dumps(self.data) if self.ok else f"{self.code}: {self.message}"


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
        """The model's tools, described by the server itself."""
        specs = []
        for tool in (await self._session.list_tools()).tools:
            if tool.name not in MODEL_TOOLS:
                continue
            schema = dict(tool.inputSchema)
            schema["properties"] = {
                name: value
                for name, value in schema.get("properties", {}).items()
                if name not in HIDDEN_ARGUMENTS
            }
            function = {
                "name": tool.name,
                "description": tool.description,
                "parameters": schema,
            }
            specs.append({"type": "function", "function": function})
        return specs

    async def call(self, tool: str, **arguments) -> ToolResult:
        arguments = {k: v for k, v in arguments.items() if v not in (None, [])}
        self._calls += 1
        event = {"type": "tool", "id": self._calls, "name": tool, "args": arguments}
        self._emit({**event, "status": "running"})
        response = await self._session.call_tool(tool, arguments)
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
