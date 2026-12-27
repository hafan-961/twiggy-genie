"""Several models behind one interface, so one service's bad day doesn't stop the chat."""

import asyncio
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable

from langchain_core.messages import AIMessage, BaseMessage

from app.agent.llm import GeminiModel, Model, OpenAIStyleModel, Request, Usage
from app.config import Settings

logger = logging.getLogger(__name__)

# After this much silence, ask again. Of 45 requests to Google on 2026-12-23, 38 were answered
# within 2 seconds, half of them within 1. The other 7 took 3 to 12, or got no answer.
SILENCE_SECONDS = 1.5
# Ask at least this often, and once more after every model has had a turn.
ROUNDS = 3
# A model that failed goes to the back of the queue for this long. So does one that was silent
# this many times in a row. Once isn't enough: requests get stuck one by one, and the next one
# to the same model is usually quick.
REST_SECONDS = 60
SILENT_TOO_OFTEN = 3
# Nobody waits longer than this for a chat. Then code does what it can, or says it's busy.
LONGEST_SECONDS = 20
# Before asking again when everyone has failed.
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
    """Asks the first model. If it fails, asks the next one. If it is silent, asks both the
    first one again and the next one, and uses whichever answer comes first.

    Rate limits and outages last a while, so a model that failed rests at the back of the
    queue. The messages after it then go straight to one that works.
    """

    name = "fallback"

    def __init__(self, models: list[Model]):
        self.models = models
        self._resting_until: dict[Model, float] = {}
        self._silent: Counter[Model] = Counter()  # times in a row

    async def understand(self, system: str, conversation: str) -> tuple[Request, Usage]:
        return await self._first_answer(lambda model: model.understand(system, conversation))

    async def act(self, messages: list[BaseMessage], tools: list[dict]) -> tuple[AIMessage, Usage]:
        return await self._first_answer(lambda model: model.act(messages, tools))

    async def _first_answer[T](self, ask: Callable[[Model], Awaitable[T]]) -> T:
        try:
            async with asyncio.timeout(LONGEST_SECONDS):
                return await self._race(ask)
        except TimeoutError:
            raise AllModelsBusy from None

    async def _race[T](self, ask: Callable[[Model], Awaitable[T]]) -> T:
        order = sorted(self.models, key=self._is_resting)  # stays in order otherwise
        rounds = max(ROUNDS, len(order) + 1)
        failed: set[Model] = set()
        running: dict[asyncio.Future[T], Model] = {}
        try:
            for number in range(1, rounds + 1):
                # First one model, then two, and so on, without those that failed.
                models = [model for model in order[:number] if model not in failed]
                if not models and not running and number > len(order):
                    await asyncio.sleep(PAUSE_SECONDS)
                    models = order
                running |= {asyncio.ensure_future(ask(model)): model for model in models}

                until = time.monotonic() + SILENCE_SECONDS
                while running:
                    left = max(until - time.monotonic(), 0) if number < rounds else None
                    done, _ = await asyncio.wait(
                        running, timeout=left, return_when=asyncio.FIRST_COMPLETED
                    )
                    if not done:
                        self._was_silent(set(running.values()))
                        break
                    for task in done:
                        model = running.pop(task)
                        if error := task.exception():
                            failed.add(model)
                            self._rest(model, f"{type(error).__name__}: {error}"[:200])
                        else:
                            self._silent[model] = 0
                            self._resting_until.pop(model, None)
                            return task.result()
            raise AllModelsBusy
        finally:
            for task in running:
                task.cancel()

    def _was_silent(self, models: set[Model]) -> None:
        for model in models:
            self._silent[model] += 1
            if self._silent[model] >= SILENT_TOO_OFTEN:
                self._rest(model, f"silent {self._silent[model]} times in a row")

    def _is_resting(self, model: Model) -> bool:
        return self._resting_until.get(model, 0) > time.monotonic()

    def _rest(self, model: Model, why: str) -> None:
        logger.warning("%s didn't answer (%s)", model.name, why)
        self._resting_until[model] = time.monotonic() + REST_SECONDS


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
        # The same model with the second key comes right after the first: limits are per account.
        for secret in (
            getattr(settings, f"{service}_api_key"),
            getattr(settings, f"{service}_api_key_2", None),
        ):
            if not (key := secret.get_secret_value() if secret else ""):
                continue
            if service == "gemini":
                models.append(GeminiModel(key, model))
            else:
                address, options = SERVICES[service]
                models.append(
                    OpenAIStyleModel(address, key, model, options, service == "openrouter")
                )
    if not models:
        return None
    logger.info("Genie uses %s", ", then ".join(model.name for model in models))
    return FallbackModel(models)
