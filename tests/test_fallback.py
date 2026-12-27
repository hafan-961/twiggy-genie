"""Switching between models, and talking to services with OpenAI's API. No network."""

import asyncio
import json

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.agent import fallback
from app.agent.fallback import SILENT_TOO_OFTEN, AllModelsBusy, FallbackModel, build_model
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

    async def understand(self, system, conversation):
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
    return (await model.understand("", ""))[1]["model"]


async def test_the_next_model_answers_if_the_first_fails():
    first, second = Scripted("first", RuntimeError("429")), Scripted("second")
    model = FallbackModel([first, second])
    assert await answered_by(model) == "second"
    # The first one rests, so the next message goes straight to the second.
    assert await answered_by(model) == "second"
    assert (first.calls, second.calls) == (1, 2)


async def test_a_silent_model_is_asked_again_together_with_the_next_one():
    first, second = Scripted("first", 5, 0.03), Scripted("second", 0.01)
    model = FallbackModel([first, second])
    async with asyncio.timeout(1):
        assert await answered_by(model) == "second"  # the quicker one
    assert (first.calls, second.calls) == (2, 1)
    await asyncio.sleep(0)
    assert first.stopped == 2  # nothing is left running

    # Being stuck once doesn't make it rest, so it is first again.
    assert await answered_by(model) == "first"


async def test_a_model_that_is_silent_every_time_rests():
    first, second = Scripted("first", *[5] * 20), Scripted("second")
    model = FallbackModel([first, second])
    async with asyncio.timeout(1):
        for _ in range(SILENT_TOO_OFTEN):
            assert await answered_by(model) == "second"
        asked = first.calls
        assert await answered_by(model) == "second"
    assert first.calls == asked


async def test_a_slow_first_answer_can_still_win():
    first, second = Scripted("first", 0.08, 5), Scripted("second", 5)
    assert await answered_by(FallbackModel([first, second])) == "first"
    assert (first.calls, second.calls) == (2, 1)


@pytest.mark.parametrize("stuck", [1, 2])
async def test_works_with_a_single_model_too(stuck):
    only = Scripted("only", *[5] * stuck)
    async with asyncio.timeout(1):
        assert await answered_by(FallbackModel([only])) == "only"
    assert only.calls == stuck + 1


async def test_a_rested_model_is_first_again(monkeypatch):
    model = FallbackModel([Scripted("first", RuntimeError()), Scripted("second")])
    monkeypatch.setattr(fallback, "REST_SECONDS", 0)
    assert await answered_by(model) == "second"
    assert await answered_by(model) == "first"


@pytest.mark.parametrize("how_many", [1, 2, 4])
async def test_everyone_gets_another_chance_before_giving_up(how_many):
    down = [RuntimeError("503")] * 5
    models = [Scripted(f"model {n}", *down) for n in range(how_many)]
    with pytest.raises(AllModelsBusy):
        await FallbackModel(models).act([], [])
    assert all(model.calls >= 2 for model in models)

    back = Scripted("back", RuntimeError("503"))
    others = [Scripted(f"model {n}", *down) for n in range(how_many - 1)]
    assert await answered_by(FallbackModel([back, *others])) == "back"


def test_uses_the_models_that_have_a_key_in_order():
    def names(**settings):
        model = build_model(Settings(_env_file=None, **settings))
        return model and [m.name for m in model.models]

    assert names(gemini_api_key="g")[:2] == ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]
    listed = "groq:openai/gpt-oss-20b, openrouter:some/model:free, gemini:g-1"
    assert names(genie_models=listed, openrouter_api_key="o", groq_api_key="q") == [
        "openai/gpt-oss-20b",
        "some/model:free",
    ]
    assert names() is None
    with pytest.raises(ValueError, match="should look like"):
        names(genie_models="gpt-oss-120b")


async def test_the_second_key_answers_when_the_first_is_out_of_requests():
    keys = {"gemini_api_key": "g", "gemini_api_key_2": "g2", "groq_api_key_2": "q2"}
    model = build_model(Settings(_env_file=None, genie_models="gemini:a,groq:b", **keys))
    assert [m.name for m in model.models] == ["a", "a", "b"]
    first, second = Scripted("same", RuntimeError("429")), Scripted("same")
    model = FallbackModel([first, second])
    assert [await answered_by(model) for _ in range(2)] == ["same", "same"]
    assert (first.calls, second.calls) == (1, 2)  # the first one rests, the second doesn't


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
    request, usage = await service.understand("Read this", "hi")
    assert request == HELLO
    assert usage == {"model": "some-model", "input_tokens": 7, "output_tokens": 3}
    [sent] = service.requests
    assert sent["model"] == "some-model" and sent["effort"] == "low"
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    schema = sent["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert set(schema["schema"]["required"]) == set(Request.model_fields)
    assert schema["schema"]["additionalProperties"] is False


async def test_tells_a_model_about_the_fields_if_its_service_does_not(service):
    service.message = {"content": HELLO.model_dump_json()}
    await service.understand("Read this", "hi")
    service._explains = True
    await service.understand("Read this", "hi")
    short, long = [sent["messages"][0]["content"] for sent in service.requests]
    assert short == "Read this"
    assert long.startswith("Read this\n") and "asks for food, as in" in long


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


async def test_nobody_waits_a_minute(monkeypatch):
    monkeypatch.setattr(fallback, "LONGEST_SECONDS", 0.3)
    with pytest.raises(AllModelsBusy):
        await answered_by(FallbackModel([Scripted("slow", *[9] * 9), Scripted("slower", *[9] * 9)]))
