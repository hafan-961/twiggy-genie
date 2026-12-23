"""Runs chat turns and streams what happens: tool calls, text, cart changes."""

import asyncio
import logging
from collections.abc import AsyncIterator

from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.agent.graph import Turn, build_graph
from app.agent.llm import Model
from app.agent.tools import connect

logger = logging.getLogger(__name__)

TURN_TIMEOUT = 90
# Too many requests, or the model service is down: worth trying again shortly.
BUSY = (ModelRateLimitError, ModelAPIError)


def _error_event(error: Exception) -> dict:
    """What to tell the user about a failed turn."""
    # The MCP client runs in a task group, so errors arrive wrapped in an exception group.
    wrapped = isinstance(error, ExceptionGroup) and error.subgroup(BUSY)
    if isinstance(error, BUSY) or wrapped:
        code, message = "MODEL_BUSY", "Genie is very busy right now. Please try again in a minute."
    else:
        code, message = "TURN_FAILED", "Genie couldn't finish that. Please try again."
    return {"type": "error", "code": code, "message": message}


class Genie:
    def __init__(self, model: Model, mcp_app, database_url: str):
        self._model = model
        self._mcp_app = mcp_app
        # LangGraph keeps chat state in Postgres. prepare_threshold=None: Neon's pooled
        # connections don't support prepared statements.
        self._pool = AsyncConnectionPool(
            database_url.replace("postgresql+psycopg://", "postgresql://", 1),
            min_size=0,
            max_size=5,
            open=False,
            check=AsyncConnectionPool.check_connection,
            kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
        )
        self._graph = None
        self._starting = asyncio.Lock()
        self._busy: dict[str, asyncio.Lock] = {}
        self._running: set[asyncio.Task] = set()

    async def _ready(self):
        """Connect on first use, so the rest of the service starts without chat."""
        async with self._starting:
            if self._graph is None:
                await self._pool.open()
                checkpointer = AsyncPostgresSaver(self._pool)
                await checkpointer.setup()
                self._graph = build_graph(checkpointer)
        return self._graph

    async def close(self) -> None:
        if self._running:
            await asyncio.wait(self._running, timeout=10)
        await self._pool.close()

    async def run(self, token: str, conversation_id: str, message: str) -> AsyncIterator[dict]:
        """Events for one turn. The turn finishes even if the listener goes away, so the
        cart and the saved conversation stay in step."""
        events: asyncio.Queue[dict | None] = asyncio.Queue()
        task = asyncio.create_task(self._turn(token, conversation_id, message, events.put_nowait))
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        task.add_done_callback(lambda _: events.put_nowait(None))
        while event := await events.get():
            yield event

    async def _turn(self, token: str, conversation_id: str, message: str, emit) -> None:
        try:
            graph = await self._ready()
            # One turn at a time per conversation, so two messages can't both act on one preview.
            async with self._busy.setdefault(conversation_id, asyncio.Lock()):
                async with asyncio.timeout(TURN_TIMEOUT):
                    async with connect(self._mcp_app, token, emit) as tools:
                        state = await graph.ainvoke(
                            {"message": message},
                            {"configurable": {"thread_id": conversation_id}},
                            context=Turn(self._model, tools, emit),
                            durability="exit",
                        )
            emit(
                {
                    "type": "done",
                    "awaiting_confirmation": bool(state.get("pending")),
                    "model": self._model.name,
                    "usage": state.get("usage", {}),
                }
            )
        except Exception as error:
            logger.exception("Chat turn failed")
            emit(_error_event(error))
            emit({"type": "cart"})
