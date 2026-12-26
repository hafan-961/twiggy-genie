"""Ears and a voice for the web app, from services that are free to start: Whisper on Groq writes
down what someone says. Sarvam reads Genie's replies aloud, and Deepgram the English ones if Sarvam
can't.

All have limits that the visitors share. When they are used up, or have no key, the web app goes on
with what the browser can do. The text goes through the same chat as typed messages, so nothing here
decides anything about an order."""

import base64
import logging
import time
from collections import OrderedDict, defaultdict

import httpx

from app.config import Settings
from app.core.errors import AppError

logger = logging.getLogger(__name__)

WHISPER = "whisper-large-v3-turbo"
WHISPER_FOR_A_WORD = "whisper-large-v3"  # slower, but it knows a "हाँ" when it hears one
SARVAM = "bulbul:v4-flash"  # knows Hindi and Indian English
DEEPGRAM = "aura-2-thalia-en"  # has no Hindi
EARS = ("ears", "ears_2")  # the two keys of Groq
VOICES = ("sarvam", "sarvam_2", "deepgram")  # asked in this order
VOICE_SECONDS = 8  # for one voice to answer, as someone is waiting
MOST_AUDIO = 1_500_000  # bytes. 45 seconds, as the web app records it
# A single word is too short to tell the language by: it takes "हाँ" for "Huh?".
ONE_WORD = 70_000  # bytes, 2 seconds with the quiet around it
# What it may expect to hear in one word. Dish names follow.
HINTS = {"en": "Yes. No. Okay.", "hi": "हाँ जी। नहीं जी। ठीक है।"}
# How sure it has to be of a word (0 is certain). A cough must not become a yes: that costs money.
SURE_ENOUGH = -0.55
MOST_LETTERS = 600  # in one reply read aloud
# So that one visitor can't use up what is free: about 100 recordings a day, and once and for all
# about 50,000 letters from Sarvam and 6 million from Deepgram.
RECORDINGS_A_DAY = 40
LETTERS_A_DAY = {"sarvam": 5_000, "deepgram": 12_000}
REST_SECONDS = 300  # after a service said that it's enough
DAY = 24 * 60 * 60
# What Whisper writes for noise, and nobody says to Genie in the middle of an order.
NOISE = {"", "you", "thank you", "thanks for watching", "thank you for watching", "subtitles"}
SURELY_NOISE = 0.6


class Voice:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        keys = {
            "ears": settings.groq_api_key,
            "ears_2": settings.groq_api_key_2,
            "sarvam": settings.sarvam_api_key,
            "sarvam_2": settings.sarvam_api_key_2,
            "deepgram": settings.deepgram_api_key,
        }
        self._keys = {name: key.get_secret_value() if key else "" for name, key in keys.items()}
        self._http = httpx.AsyncClient(timeout=15, transport=transport)
        self._resting: dict[str, float] = {}
        self._used: dict[tuple[str, int], list[tuple[float, int]]] = defaultdict(list)
        self._said: OrderedDict[tuple[str, str], bytes] = OrderedDict()  # the latest few

    @property
    def can_hear(self) -> bool:
        return any(self._is_ready(service) for service in EARS)

    @property
    def can_speak(self) -> bool:
        return any(self._is_ready(service) for service in VOICES)

    async def close(self) -> None:
        await self._http.aclose()

    async def hear(self, user_id: int, audio: bytes, language: str, names: str) -> str:
        """What someone said, in English or Hindi, whichever they spoke. `language`: the one
        they spoke last, for a single word or if Whisper hears a third language. `names`: of
        dishes, so that it spells them as the menus do."""
        if not self.can_hear:
            raise _unavailable()
        if len(audio) > MOST_AUDIO:
            raise AppError("INVALID_INPUT", "That was too long. Say it in fewer words.")
        self._count("ears", user_id, 1, RECORDINGS_A_DAY)
        short = len(audio) < ONE_WORD
        if short:
            heard = await self._write_down(audio, language, names, WHISPER_FOR_A_WORD)
        else:
            heard = await self._write_down(audio, None, names)
        spoken = str(heard.get("language", "")).lower()
        if not short and spoken not in ("english", "en", "hindi", "hi"):
            # Spoken Hindi and Urdu are the same to it, but we read only the Hindi letters.
            language = "hi" if spoken in ("urdu", "ur") else language
            heard = await self._write_down(audio, language, names)
        parts = heard.get("segments") or []
        if parts and all(part.get("no_speech_prob", 0) > SURELY_NOISE for part in parts):
            return ""
        if short and any(part.get("avg_logprob", 0) < SURE_ENOUGH for part in parts):
            return ""
        text = " ".join(str(heard.get("text", "")).split())
        return "" if text.lower().strip(" .!") in NOISE else text

    async def _write_down(
        self, audio: bytes, language: str | None, names: str, model: str = WHISPER
    ) -> dict:
        hint = HINTS[language] if model == WHISPER_FOR_A_WORD else "Ordering food:"
        for service in EARS:
            if not self._is_ready(service):
                continue
            try:
                response = await self._ask(
                    service,
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {self._keys[service]}"},
                    files={"file": ("speech.wav", audio, "audio/wav")},
                    data={
                        "model": model,
                        "prompt": f"{hint} {names}.",
                        "temperature": "0",
                        "response_format": "verbose_json",
                        **({"language": language} if language else {}),
                    },
                )
            except AppError:
                continue
            return response.json()
        raise _unavailable()

    async def say(self, user_id: int, text: str, language: str) -> bytes:
        """A reply as sound, in MP3: from Sarvam, or else from Deepgram."""
        if sound := self._said.get((language, text)):
            return sound
        counted = set()  # both keys of Sarvam share what a visitor may use
        for service in VOICES:
            if not self._is_ready(service) or (service == "deepgram" and language != "en"):
                continue
            company = service.removesuffix("_2")
            try:
                if company not in counted:
                    self._count(company, user_id, len(text), LETTERS_A_DAY[company])
                    counted.add(company)
                if company == "sarvam":
                    sound = await self._sarvam_says(service, text, language)
                else:
                    sound = await self._deepgram_says(text)
            except AppError:
                continue
            self._said[(language, text)] = sound
            if len(self._said) > 100:
                self._said.popitem(last=False)
            return sound
        raise _unavailable()

    async def _sarvam_says(self, service: str, text: str, language: str) -> bytes:
        response = await self._ask(
            service,
            "https://api.sarvam.ai/text-to-speech",
            headers={"api-subscription-key": self._keys[service]},
            json={
                "model": SARVAM,
                "text": text,
                "language_code": f"{language}-IN",
                "speaker": f"simran_{language}_conversation",
                "output_audio_codec": "mp3",
                "speech_sample_rate": 24000,
                "pace": 1.15,  # its own speed is slow for a list of dishes
            },
            timeout=VOICE_SECONDS,
        )
        try:
            sound = b"".join(base64.b64decode(part) for part in response.json()["audios"])
        except (ValueError, KeyError, TypeError):
            sound = b""
        if not sound:
            logger.warning("No %s (an answer without sound)", service)
            raise _unavailable()
        return sound

    async def _deepgram_says(self, text: str) -> bytes:
        response = await self._ask(
            "deepgram",
            "https://api.deepgram.com/v1/speak",
            params={"model": DEEPGRAM, "encoding": "mp3"},
            headers={"Authorization": f"Token {self._keys['deepgram']}"},
            json={"text": text},
            timeout=VOICE_SECONDS,
        )
        return response.content

    def _is_ready(self, service: str) -> bool:
        return bool(self._keys[service]) and self._is_awake(service)

    async def _ask(self, service: str, url: str, **request) -> httpx.Response:
        try:
            response = await self._http.post(url, **request)
            response.raise_for_status()
        except httpx.HTTPError as error:
            status = (
                error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
            )
            logger.warning("No %s (%s)", service, status or type(error).__name__)
            if status in (401, 402, 403, 429):  # a wrong key, or used up
                wait = error.response.headers.get("retry-after", "")
                rest = min(int(wait) + 1, REST_SECONDS) if wait.isdigit() else REST_SECONDS
                self._resting[service] = time.monotonic() + rest
            raise _unavailable() from None  # the error may hold the key
        return response

    def _is_awake(self, service: str) -> bool:
        return self._resting.get(service, 0) <= time.monotonic()

    def _count(self, service: str, user_id: int, amount: int, most: int) -> None:
        now, key = time.monotonic(), (service, user_id)
        used = [(at, count) for at, count in self._used[key] if at > now - DAY]
        if sum(count for _, count in used) + amount > most:
            raise _unavailable()
        self._used[key] = [*used, (now, amount)]


def _unavailable() -> AppError:
    return AppError("VOICE_UNAVAILABLE", "The voice service is busy. Your browser takes over.")
