"""A tiny MCP client for tests."""

from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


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


async def call(url, token, tool, **arguments):
    """Return (result, None) on success, or (None, error text)."""
    async with client(url, token) as session:
        result = await session.call_tool(tool, arguments)
    if result.isError:
        return None, result.content[0].text
    return result.structuredContent, None


async def ok(url, token, tool, **arguments):
    result, error = await call(url, token, tool, **arguments)
    assert error is None, error
    return result


async def refused(url, token, tool, code, **arguments):
    result, error = await call(url, token, tool, **arguments)
    assert error is not None, f"{tool} should have been refused, got {result}"
    assert error.startswith(f"{code}: "), error
    return error
