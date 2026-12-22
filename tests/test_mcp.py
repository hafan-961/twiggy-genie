"""A real MCP client talking to a real server over HTTP."""

import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import Settings
from app.core import auth
from app.db.models import Cart
from app.main import create_app
from tests.conftest import TEST_DATABASE_URL

PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest_asyncio.fixture(scope="module")
async def url(sessions):
    settings = Settings(
        _env_file=None, database_url=TEST_DATABASE_URL, public_url="https://twiggy.example.com"
    )
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host="127.0.0.1", port=0, log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        assert not task.done(), "server failed to start"
        await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    await task


@pytest.fixture
def new_token(sessions):
    async def make(ttl_days=1, extra_allergens=None, **profile):
        async with sessions() as session, session.begin():
            user = await auth.create_user(
                session, **{"diet": "nonveg", "city": "Bengaluru", **profile}
            )
            if extra_allergens:
                session.add(Cart(user_id=user.id, extra_allergens=extra_allergens))
            return await auth.create_token(session, user.id, ttl_days)

    return make


@asynccontextmanager
async def client(url, token):
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx.AsyncClient(headers=headers) as http,
        streamable_http_client(url, http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


async def menu(url, token, restaurant_id="R001"):
    async with client(url, token) as session:
        result = await session.call_tool("get_menu", {"restaurant_id": restaurant_id})
    assert not result.isError, result.content
    return result.structuredContent


async def post(url, headers):
    async with httpx.AsyncClient() as http:
        return await http.post(url, json=PING, headers={**ACCEPT, **headers})


async def test_requests_without_a_valid_token_are_rejected(url, new_token):
    expired = await new_token(ttl_days=-1)
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": f"Bearer {expired}"}):
        assert (await post(url, headers)).status_code == 401


async def test_public_host_name_is_accepted_and_others_are_not(url, new_token):
    bearer = {"Authorization": f"Bearer {await new_token()}"}
    ours = await post(url, {**bearer, "Host": "twiggy.example.com"})
    assert ours.status_code == 200
    other = await post(url, {**bearer, "Host": "evil.example.com"})
    assert other.status_code == 421


async def test_get_menu_has_typed_input_and_output(url, new_token):
    async with client(url, await new_token()) as session:
        (tool,) = (await session.list_tools()).tools
    assert tool.name == "get_menu"
    assert tool.inputSchema["required"] == ["restaurant_id"]
    assert "dishes" in tool.outputSchema["properties"]


async def test_menu_follows_the_token_owners_profile(url, new_token):
    jain, anyone = await asyncio.gather(new_token(diet="jain", allergens=["gluten"]), new_token())
    strict, full = await asyncio.gather(menu(url, jain), menu(url, anyone))
    assert len(full["dishes"]) == 25
    assert 0 < len(strict["dishes"]) < 25
    assert all(d["jain_friendly"] and "gluten" not in d["allergens"] for d in strict["dishes"])
    assert "description" not in str(full)


async def test_allergy_added_to_the_cart_applies_to_the_menu(url, new_token):
    result = await menu(url, await new_token(extra_allergens=["gluten"]))
    assert result["hidden_count"] > 0
    assert not any("gluten" in d["allergens"] for d in result["dishes"])


async def test_rule_errors_reach_the_client_with_a_code(url, new_token):
    async with client(url, await new_token()) as session:
        result = await session.call_tool("get_menu", {"restaurant_id": "R999"})
    assert result.isError
    assert "NOT_FOUND" in result.content[0].text
