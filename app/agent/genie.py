"""Runs chat turns and streams what happens: tool calls, text, cart changes."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.agent.fallback import AllModelsBusy
from app.agent.graph import Turn, add_usage, build_graph, wants_yes_or_no
from app.agent.hindi import Translator, language_to_use
from app.agent.llm import Model
from app.agent.tools import connect
from app.core.memory import Memories
from app.core.moment import Moment

logger = logging.getLogger(__name__)

TURN_TIMEOUT = 60


def _error_event(error: Exception) -> dict:
    """What to tell the user about a failed turn."""
    # The MCP client runs in a task group, so errors arrive wrapped in an exception group.
    wrapped = isinstance(error, ExceptionGroup) and error.subgroup(AllModelsBusy)
    if isinstance(error, AllModelsBusy) or wrapped:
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
        self._specs: list[dict] = []  # the tools never change while we run, so ask once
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

    async def run(
        self,
        token: str,
        conversation_id: str,
        message: str,
        memories: Memories,
        name: str,
        moment: Moment | None = None,
    ) -> AsyncIterator[dict]:
        """Events for one turn. The turn finishes even if the listener goes away, so the
        cart and the saved conversation stay in step."""
        events: asyncio.Queue[dict | None] = asyncio.Queue()
        turn = self._turn(
            token, conversation_id, message, memories, name, moment, events.put_nowait
        )
        task = asyncio.create_task(turn)
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        task.add_done_callback(lambda _: events.put_nowait(None))
        language = language_to_use(message, [])  # until the graph has looked at the chat so far
        hindi = Translator(self._model, language) if language != "English" else None
        while event := await events.get():
            if event["type"] == "language":
                hindi = Translator(self._model, event["language"])
            elif not hindi:
                yield event
            else:
                for each in await hindi.turn(event):
                    if each["type"] == "done" and hindi.used:
                        each["usage"] = add_usage(each["usage"], hindi.used)
                    yield each

    async def _turn(
        self,
        token: str,
        conversation_id: str,
        message: str,
        memories: Memories,
        name: str,
        moment: Moment | None,
        emit: Callable[[dict], None],
    ) -> None:
        try:
            graph = await self._ready()
            # One turn at a time per conversation, so two messages can't both act on one preview.
            async with self._busy.setdefault(conversation_id, asyncio.Lock()):
                async with asyncio.timeout(TURN_TIMEOUT):
                    async with connect(self._mcp_app, token, emit) as tools:
                        self._specs = self._specs or await tools.specs()
                        turn = Turn(self._model, tools, self._specs, emit, memories, name, moment)
                        state = await graph.ainvoke(
                            {"message": message},
                            {"configurable": {"thread_id": conversation_id}},
                            context=turn,
                            durability="exit",
                        )
            emit(
                {
                    "type": "done",
                    "awaiting_confirmation": bool(state.get("pending")),
                    "yes_or_no": wants_yes_or_no(state),
                    "diet": state.get("limits", {}).get("diet"),  # asked for in this chat
                    "avoid": state.get("allergens", []),  # and what to leave out
                    "usage": state.get("usage", {}),
                }
            )
        except Exception as error:
            logger.exception("Chat turn failed")
            emit(_error_event(error))
            emit({"type": "cart"})
