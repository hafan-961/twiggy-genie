"""Switching between models, and talking to services with OpenAI's API. No network."""

import asyncio
import json

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.agent import fallback
from app.agent.fallback import CHANCES, AllModelsBusy, FallbackModel, build_model
from app.agent.llm import OpenAIStyleModel, Request
from app.config import Settings

HELLO = Request(intent="other", has_food_signal=False)


class Scripted:
    """Answers, or does as told first: raises an error, or waits some seconds."""

    def __init__(self, name, *outcomes):
        self.name, self.outcomes = name, list(outcomes)
        self.calls = self.stopped = 0

    async def _outcome(self):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else 0
        if isinstance(outcome, Exception):
            raise outcome
        try:
            await asyncio.sleep(outcome)
        except asyncio.CancelledError:
            self.stopped += 1
            raise

    async def understand(self, system, messages):
        await self._outcome()
        return HELLO, {"model": self.name}

    async def act(self, messages, tools):
        await self._outcome()
        return AIMessage("Hello"), {"model": self.name}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(fallback, "SILENCE_SECONDS", 0.05)
    monkeypatch.setattr(fallback, "PAUSE_SECONDS", 0)


async def answered_by(model):
    return (await model.understand("", []))[1]["model"]


@pytest.mark.parametrize("trouble", [RuntimeError("429"), 5])
async def test_the_next_model_answers_if_the_first_fails_or_is_silent(trouble):
    first, second = Scripted("first", trouble), Scripted("second")
    model = FallbackModel([first, second])
    async with asyncio.timeout(1):
        assert await answered_by(model) == "second"

        # The first one rests, so the next message doesn't wait for it again.
        assert await answered_by(model) == "second"
    assert first.calls == 1
    await asyncio.sleep(0)
    assert first.stopped == (trouble == 5)  # and isn't left running


async def test_a_slow_first_model_can_still_win():
    first, second = Scripted("first", 0.1), Scripted("second", 5)
    assert await answered_by(FallbackModel([first, second])) == "first"
    assert second.calls == 1


@pytest.mark.parametrize("stuck", [1, 2])
async def test_asks_the_same_model_again_when_everyone_is_silent(stuck):
    # Now and then a request gets stuck, while a new one is answered at once.
    only = Scripted("only", *[5] * stuck)
    model = FallbackModel([only])
    async with asyncio.timeout(1):
        assert await answered_by(model) == "only"
    assert only.calls == stuck + 1
    assert not model._is_resting(only)


async def test_a_rested_model_is_first_again(monkeypatch):
    model = FallbackModel([Scripted("first", RuntimeError()), Scripted("second")])
    monkeypatch.setattr(fallback, "REST_SECONDS", 0)
    assert await answered_by(model) == "second"
    assert await answered_by(model) == "first"


async def test_everyone_gets_a_few_chances_before_giving_up():
    down = [RuntimeError("503")] * CHANCES
    first, second = Scripted("first", *down), Scripted("second", *down)
    with pytest.raises(AllModelsBusy):
        await FallbackModel([first, second]).act([], [])
    assert (first.calls, second.calls) == (CHANCES, CHANCES)

    once = Scripted("only", RuntimeError("503"))
    assert await answered_by(FallbackModel([once])) == "only"


def test_uses_the_models_that_have_a_key_in_order():
    def names(**settings):
        model = build_model(Settings(_env_file=None, **settings))
        return model and [m.name for m in model.models]

    assert names(gemini_api_key="g") == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    listed = "groq:openai/gpt-oss-20b, openrouter:some/model:free, gemini:g-1"
    assert names(genie_models=listed, openrouter_api_key="o", groq_api_key="q") == [
        "openai/gpt-oss-20b",
        "some/model:free",
    ]
    assert names() is None
    with pytest.raises(ValueError, match="should look like"):
        names(genie_models="gpt-oss-120b")


# --- services with OpenAI's API ---


@pytest.fixture
def service():
    """A stand-in for Groq. Returns the model and the requests it received."""
    model = OpenAIStyleModel("https://example.com/v1/", "key", "some-model", {"effort": "low"})
    model.requests, model.message = [], {}

    def answer(request):
        assert request.url == "https://example.com/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer key"
        model.requests.append(json.loads(request.content))
        if model.message is None:
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        usage = {"prompt_tokens": 7, "completion_tokens": 3}
        return httpx.Response(200, json={"choices": [{"message": model.message}], "usage": usage})

    model._http._transport = httpx.MockTransport(answer)
    return model


async def test_reads_a_message_with_a_strict_schema(service):
    service.message = {"content": HELLO.model_dump_json()}
    request, usage = await service.understand("Read this", [HumanMessage("hi")])
    assert request == HELLO
    assert usage == {"model": "some-model", "input_tokens": 7, "output_tokens": 3}
    [sent] = service.requests
    assert sent["model"] == "some-model" and sent["effort"] == "low"
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    schema = sent["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert set(schema["schema"]["required"]) == set(Request.model_fields)
    assert schema["schema"]["additionalProperties"] is False


async def test_calls_tools_after_another_model_started_the_turn(service):
    call = {"name": "add_to_cart", "arguments": '{"dish_id": "D1", "say": "Enjoy"}'}
    service.message = {"content": None, "tool_calls": [{"id": "c2", "function": call}]}
    # A call the way Gemini leaves it, with parts that other services would reject.
    earlier = AIMessage(
        [{"type": "text", "text": "Looking", "extras": {"signature": "abc"}}],
        tool_calls=[{"name": "search_restaurants", "args": {"query": "dosa"}, "id": "c1"}],
    )
    history = [
        SystemMessage("You are Genie"),
        HumanMessage("a dosa"),
        earlier,
        ToolMessage('{"restaurants":[]}', tool_call_id="c1", name="search_restaurants"),
    ]
    tools = [{"type": "function", "function": {"name": "add_to_cart", "parameters": {}}}]
    answer, _ = await service.act(history, tools)
    assert answer.tool_calls[0]["args"] == {"dish_id": "D1", "say": "Enjoy"}
    [sent] = service.requests
    assert sent["tools"] == tools
    assert sent["messages"][2]["content"] == "Looking"
    assert sent["messages"][2]["tool_calls"][0]["function"]["name"] == "search_restaurants"
    assert sent["messages"][3]["role"] == "tool" and sent["messages"][3]["tool_call_id"] == "c1"


async def test_takes_plain_text_but_not_an_empty_or_refused_answer(service):
    service.message = {"content": "Which dish?"}
    answer, _ = await service.act([HumanMessage("hi")], [])
    assert answer.text == "Which dish?" and not answer.tool_calls

    service.message = {"content": ""}
    with pytest.raises(ValueError, match="nothing"):
        await service.act([HumanMessage("hi")], [])
    service.message = None
    with pytest.raises(httpx.HTTPStatusError, match="429"):
        await service.act([HumanMessage("hi")], [])
