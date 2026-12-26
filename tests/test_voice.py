"""The voice endpoints, with stand-ins for Groq, Sarvam and Deepgram."""

import base64
import json

import httpx
import pytest
import pytest_asyncio

from app.config import Settings
from app.main import create_app
from app.voice import RECORDINGS_A_DAY, Voice
from tests.conftest import TEST_DATABASE_URL, running

WAV = b"RIFF" + b"\0" * 100_000
ONE_WORD = b"RIFF" + b"\0" * 30_000
KEYS = {"groq_api_key": "groq-key", "sarvam_api_key": "sarvam-key", "deepgram_api_key": "deep-key"}


class Services:
    """What the services answer, and what they were asked."""

    def __init__(self):
        self.asked: list[httpx.Request] = []
        self.down: dict[str, int] = {}  # part of the host: status
        self.language = "English"
        self.sure = -0.2
        self.status, self.heard, self.noise = 200, " Show me\n rasmalai ", 0.01

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        status = next((s for name, s in self.down.items() if name in request.url.host), self.status)
        if status != 200:
            return httpx.Response(status, text="groq-key sarvam-key deep-key")
        if "groq" in request.url.host:
            segments = [{"no_speech_prob": self.noise, "avg_logprob": self.sure}]
            return httpx.Response(
                200, json={"text": self.heard, "segments": segments, "language": self.language}
            )
        if "sarvam" in request.url.host:
            audios = [base64.b64encode(b"ID3 sarvam").decode()]
            return httpx.Response(200, json={"audios": audios})
        return httpx.Response(200, content=b"ID3 deepgram")


@pytest_asyncio.fixture
async def talk(sessions, new_token):
    """(client with a login, the services, the app)"""
    services = Services()
    settings = Settings(_env_file=None, database_url=TEST_DATABASE_URL, **KEYS)
    app = create_app(settings)
    app.state.voice = Voice(settings, httpx.MockTransport(services))
    async with running(app) as base:
        login = {"Authorization": f"Bearer {await new_token()}"}
        async with httpx.AsyncClient(base_url=base, headers=login) as client:
            yield client, services, app


async def test_writes_down_what_someone_said(talk):
    client, services, _ = talk
    assert (await client.get("/api/voice")).json() == {"hear": True, "speak": True}
    response = await client.post("/api/voice/hear?language=hi", content=WAV)
    assert response.json() == {"text": "Show me rasmalai"}
    [asked] = services.asked
    body = asked.content.decode(errors="ignore")
    assert "whisper-large-v3-turbo" in body and "Butter Chicken" in body
    assert 'name="language"' not in body  # it finds out by itself
    assert asked.headers["authorization"] == "Bearer groq-key"


@pytest.mark.parametrize(
    "heard_as, chosen, asked_for",
    [("Urdu", "en", "hi"), ("Welsh", "en", "en"), ("Hindi", "en", "")],
)
async def test_hears_english_and_hindi_only(talk, heard_as, chosen, asked_for):
    client, services, _ = talk
    services.language = heard_as
    await client.post(f"/api/voice/hear?language={chosen}", content=WAV)
    again = [asked.content.decode(errors="ignore") for asked in services.asked[1:]]
    assert len(again) == bool(asked_for)
    assert all(f'name="language"\r\n\r\n{asked_for}\r\n' in body for body in again)


async def test_a_single_word_is_in_the_language_of_the_talk(talk):
    client, services, _ = talk
    services.language, services.heard = "Welsh", "हाँ"
    response = await client.post("/api/voice/hear?language=hi", content=ONE_WORD)
    assert response.json() == {"text": "हाँ"}
    [asked] = services.asked
    body = asked.content.decode(errors="ignore")
    assert 'name="language"\r\n\r\nhi\r\n' in body and "whisper-large-v3\r\n" in body


async def test_a_cough_is_no_yes(talk):
    client, services, _ = talk
    services.heard, services.sure = "हाँ", -0.63
    response = await client.post("/api/voice/hear?language=hi", content=ONE_WORD)
    assert response.json() == {"text": ""}


@pytest.mark.parametrize("heard, noise", [("Thank you.", 0.1), ("yes", 0.9), ("", 0.1)])
async def test_noise_is_no_message(talk, heard, noise):
    client, services, _ = talk
    services.heard, services.noise = heard, noise
    assert (await client.post("/api/voice/hear", content=WAV)).json() == {"text": ""}


async def test_reads_a_reply_aloud_once(talk):
    client, services, _ = talk
    say = {"text": "Dal & <voice name='x'>rice</voice>, 200 rupees", "language": "hi"}
    for _ in range(2):
        response = await client.post("/api/voice/say", json=say)
        assert (
            response.content == b"ID3 sarvam" and response.headers["content-type"] == "audio/mpeg"
        )
    [asked] = services.asked  # the second time from memory
    body = json.loads(asked.content)
    assert body["text"] == say["text"] and body["language_code"] == "hi-IN"
    assert asked.headers["api-subscription-key"] == "sarvam-key"
    assert (await client.post("/api/voice/say", json={"text": "x" * 601})).status_code == 422


async def test_when_a_service_has_had_enough_the_browser_takes_over(talk):
    client, services, _ = talk
    services.status = 429
    refused = await client.post("/api/voice/hear", content=WAV)
    assert refused.status_code == 503 and refused.json()["code"] == "VOICE_UNAVAILABLE"
    assert "key" not in refused.text
    assert (await client.get("/api/voice")).json() == {"hear": False, "speak": True}
    await client.post("/api/voice/hear", content=WAV)
    assert len(services.asked) == 1  # it isn't asked again for a while


async def test_deepgram_reads_english_when_sarvam_is_used_up(talk):
    client, services, _ = talk
    services.down = {"sarvam": 402}
    for text in ("Hello", "Hello again"):
        response = await client.post("/api/voice/say", json={"text": text})
        assert response.content == b"ID3 deepgram"
    hosts = [asked.url.host for asked in services.asked]
    assert hosts == ["api.sarvam.ai", "api.deepgram.com", "api.deepgram.com"]
    assert services.asked[1].headers["authorization"] == "Token deep-key"
    hindi = await client.post("/api/voice/say", json={"text": "नमस्ते", "language": "hi"})
    assert hindi.status_code == 503 and "key" not in hindi.text  # it has no Hindi
    assert len(services.asked) == 3


async def test_the_second_sarvam_key_comes_before_deepgram(sessions):
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        key = request.headers.get("api-subscription-key", "deepgram")
        asked.append(key)
        if key == "first" or used_up:
            return httpx.Response(402 if "deepgram" not in key else 200, content=b"ID3 deepgram")
        audios = [base64.b64encode(b"ID3 second").decode()]
        return httpx.Response(200, json={"audios": audios})

    used_up = False
    keys = {"sarvam_api_key": "first", "sarvam_api_key_2": "second", "deepgram_api_key": "deep"}
    settings = Settings(_env_file=None, database_url=TEST_DATABASE_URL, **keys)
    voice = Voice(settings, httpx.MockTransport(answer))
    assert await voice.say(1, "नमस्ते", "hi") == b"ID3 second"  # so Hindi has a backup too
    assert await voice.say(1, "Hello", "en") == b"ID3 second"
    assert asked == ["first", "second", "second"]  # the first one rests
    used_up = True
    assert await voice.say(1, "Hello again", "en") == b"ID3 deepgram"
    assert asked[3:] == ["second", "deepgram"]
    await voice.close()


async def test_the_second_groq_key_hears_when_the_first_is_used_up():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.headers["authorization"])
        if asked[-1] == "Bearer first":
            return httpx.Response(429)
        return httpx.Response(200, json={"text": "Hello", "language": "English"})

    keys = {"groq_api_key": "first", "groq_api_key_2": "second"}
    settings = Settings(_env_file=None, database_url=TEST_DATABASE_URL, **keys)
    voice = Voice(settings, httpx.MockTransport(answer))
    for _ in range(2):
        assert await voice.hear(1, WAV, "en", "dosa") == "Hello"
    assert asked == ["Bearer first", "Bearer second", "Bearer second"] and voice.can_hear
    await voice.close()


async def test_one_visitor_leaves_some_of_sarvam_for_others(talk):
    client, services, _ = talk
    for number in range(9):  # 600 letters each
        await client.post("/api/voice/say", json={"text": str(number) * 600})
    hosts = [asked.url.host for asked in services.asked]
    assert hosts == ["api.sarvam.ai"] * 8 + ["api.deepgram.com"]


async def test_one_visitor_cannot_use_up_all_of_it(talk, new_token):
    client, _, app = talk
    for _ in range(RECORDINGS_A_DAY):
        app.state.rate_limits.clear()
        assert (await client.post("/api/voice/hear", content=WAV)).status_code == 200
    app.state.rate_limits.clear()
    assert (await client.post("/api/voice/hear", content=WAV)).status_code == 503
    client.headers["Authorization"] = f"Bearer {await new_token()}"
    assert (await client.post("/api/voice/hear", content=WAV)).status_code == 200


async def test_needs_a_login_and_a_recording(talk):
    client, services, _ = talk
    assert (await client.post("/api/voice/hear", content=b"hello")).status_code == 422
    assert (await client.post("/api/voice/hear", content=WAV * 20)).status_code == 422
    client.headers.pop("Authorization")
    assert (await client.get("/api/voice")).status_code == 401
    assert (await client.post("/api/voice/hear", content=WAV)).status_code == 401
    assert (await client.post("/api/voice/say", json={"text": "hi"})).status_code == 401
    assert services.asked == []


async def test_without_keys_nothing_is_offered(sessions, new_token):
    app = create_app(Settings(_env_file=None, database_url=TEST_DATABASE_URL))
    async with running(app) as base:
        login = {"Authorization": f"Bearer {await new_token()}"}
        async with httpx.AsyncClient(base_url=base, headers=login) as client:
            assert (await client.get("/api/voice")).json() == {"hear": False, "speak": False}
            assert (await client.post("/api/voice/say", json={"text": "hi"})).status_code == 503
