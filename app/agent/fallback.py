"""Several models behind one interface, so one service's bad day doesn't stop the chat."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from langchain_core.messages import AIMessage, BaseMessage

from app.agent.llm import GeminiModel, Model, OpenAIStyleModel, Request, Usage
from app.config import Settings

logger = logging.getLogger(__name__)

# After this much silence, ask another model too. Of 45 requests to Google on 2026-12-23, 38 were
# answered within 2 seconds, half of them within 1. The other 7 took 3 to 12, or got no answer.
SILENCE_SECONDS = 1.5
# A request gets stuck by itself: the same model may answer the next one at once. So each model
# gets a few chances.
CHANCES = 3
# A model that failed, or was beaten after its silence, goes to the back of the queue for a while.
REST_SECONDS = 60
# Before asking a model that failed again, when nobody else is left to ask.
PAUSE_SECONDS = 1

# OpenAI-style services: address, and what to add to every request.
SERVICES = {
    "groq": ("https://api.groq.com/openai/v1/", {"reasoning_effort": "low"}),
    "openrouter": (
        "https://openrouter.ai/api/v1/",
        {
            "reasoning": {"effort": "low"},
            # Only hosts that support tools and strict output, fastest first.
            "provider": {"require_parameters": True, "sort": "latency"},
        },
    ),
}


class AllModelsBusy(Exception):
    """No model answered. The log has the reason for each."""


class FallbackModel:
    """Asks the first model. If it fails or stays silent, asks the next one as well, and uses
    whichever answers first.

    Rate limits and outages last a while, so a model that failed rests at the back of the
    queue. The messages after it then go straight to one that works.
    """

    name = "fallback"

    def __init__(self, models: list[Model]):
        self.models = models
        self._resting_until: dict[str, float] = {}

    async def understand(self, system: str, messages: list[BaseMessage]) -> tuple[Request, Usage]:
        return await self._first_answer(lambda model: model.understand(system, messages))

    async def act(self, messages: list[BaseMessage], tools: list[dict]) -> tuple[AIMessage, Usage]:
        return await self._first_answer(lambda model: model.act(messages, tools))

    async def _first_answer[T](self, ask: Callable[[Model], Awaitable[T]]) -> T:
        order = sorted(self.models, key=self._is_resting)  # stays in order otherwise
        waiting = order * CHANCES
        failed: set[str] = set()
        running: dict[asyncio.Future[T], Model] = {}
        try:
            while waiting or running:
                if waiting:
                    model = waiting.pop(0)
                    if model.name in failed and not running:
                        await asyncio.sleep(PAUSE_SECONDS)
                    running[asyncio.ensure_future(ask(model))] = model
                done, _ = await asyncio.wait(
                    running,
                    timeout=SILENCE_SECONDS if waiting else None,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                answered = None
                for task in done:
                    model = running.pop(task)
                    if error := task.exception():
                        failed.add(model.name)
                        self._rest(model, f"{type(error).__name__}: {error}"[:200])
                    else:
                        answered = task, model
                if answered:
                    task, winner = answered
                    self._resting_until.pop(winner.name, None)
                    for slow in running.values():
                        if slow is not winner:
                            self._rest(slow, "too slow")
                    return task.result()
            raise AllModelsBusy
        finally:
            for task in running:
                task.cancel()

    def _is_resting(self, model: Model) -> bool:
        return self._resting_until.get(model.name, 0) > time.monotonic()

    def _rest(self, model: Model, why: str) -> None:
        logger.warning("%s didn't answer (%s)", model.name, why)
        self._resting_until[model.name] = time.monotonic() + REST_SECONDS


def build_model(settings: Settings) -> FallbackModel | None:
    """The models in GENIE_MODELS whose service has a key. None if there are none."""
    models: list[Model] = []
    for entry in settings.genie_models.split(","):
        service, _, model = entry.strip().partition(":")
        if service not in ("gemini", *SERVICES) or not model:
            raise ValueError(
                f"GENIE_MODELS: '{entry.strip()}' should look like gemini:MODEL, groq:MODEL or "
                "openrouter:MODEL"
            )
        secret = getattr(settings, f"{service}_api_key")
        if not (key := secret.get_secret_value() if secret else ""):
            continue
        if service == "gemini":
            models.append(GeminiModel(key, model))
        else:
            address, options = SERVICES[service]
            models.append(OpenAIStyleModel(address, key, model, options))
    if not models:
        return None
    logger.info("Genie uses %s", ", then ".join(model.name for model in models))
    return FallbackModel(models)
