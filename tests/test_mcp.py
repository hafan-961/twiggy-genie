"""A real MCP client talking to a real server over HTTP."""

import asyncio

import httpx

from tests.mcp_client import client, ok

PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
ACCEPT = {"Accept": "application/json, text/event-stream"}
TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def menu(url, token, restaurant_id="R001"):
    return await ok(url, token, "get_menu", restaurant_id=restaurant_id)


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


async def test_the_eight_tools_have_typed_inputs_and_outputs(url, new_token):
    async with client(url, await new_token()) as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
    assert set(tools) == TOOLS
    assert all(t.outputSchema["properties"] and t.description for t in tools.values())
    assert tools["get_menu"].inputSchema["required"] == ["restaurant_id"]
    assert tools["add_to_cart"].inputSchema["required"] == ["dish_id"]
    assert tools["place_order"].inputSchema["required"] == ["confirmation_id"]
    assert tools["cancel_order"].inputSchema["required"] == ["order_id"]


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


async def test_a_change_over_the_limit_is_only_refused_on_request(url, new_token):
    async with client(url, await new_token()) as session:
        dish = {"dish_id": "D0001", "max_total": 1}
        refused = await session.call_tool("add_to_cart", dish | {"hold_to_limit": True})
        assert refused.isError and refused.content[0].text.startswith("LIMIT_EXCEEDED: ")
        assert not (await session.call_tool("add_to_cart", dish)).isError


async def test_rule_errors_reach_the_client_with_a_code(url, new_token):
    async with client(url, await new_token()) as session:
        result = await session.call_tool("get_menu", {"restaurant_id": "R999"})
    assert result.isError
    assert "NOT_FOUND" in result.content[0].text
