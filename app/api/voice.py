"""Speech for the web app: what someone said as text, and a reply as sound."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import Db, RateLimit, UserId
from app.core import rules
from app.core.errors import AppError
from app.db.models import Dish
from app.db.session import read_only
from app.voice import MOST_AUDIO, MOST_LETTERS, Voice

router = APIRouter(prefix="/api/voice")
Language = Literal["en", "hi"]
MOST_NAMES = 650  # letters. Whisper reads no more


class CanDo(BaseModel):
    hear: bool
    speak: bool


class Heard(BaseModel):
    text: str


class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=MOST_LETTERS)
    language: Language = "en"


def _voice(request: Request) -> Voice:
    return request.app.state.voice


@router.get("")
async def can_do(request: Request, _: UserId) -> CanDo:
    """What the web app can leave to us. The rest it does with the browser."""
    voice = _voice(request)
    return CanDo(hear=voice.can_hear, speak=voice.can_speak)


@router.post("/hear", dependencies=[Depends(RateLimit(20))])
async def hear(
    request: Request, user_id: UserId, sessions: Db, language: Annotated[Language, Query()] = "en"
) -> Heard:
    """The body is a WAV recording."""
    audio = bytearray()
    async for piece in request.stream():
        audio += piece
        if len(audio) > MOST_AUDIO:
            raise AppError("INVALID_INPUT", "That was too long. Say it in fewer words.")
    if audio[:4] != b"RIFF":
        raise AppError("INVALID_INPUT", "Send a WAV recording.")
    if not hasattr(request.app.state, "dish_names"):  # they never change while we run
        async with read_only(sessions) as session:
            names = await session.scalars(select(Dish.name).distinct())
            kinds = ", ".join(sorted({rules.dish_kind(name) for name in names}))
        request.app.state.dish_names = kinds[:MOST_NAMES].rpartition(",")[0] or kinds
    names = request.app.state.dish_names
    return Heard(text=await _voice(request).hear(user_id, bytes(audio), language, names))


# The web app asks for each sentence of a reply, all at once.
@router.post("/say", dependencies=[Depends(RateLimit(90))])
async def say(body: SayIn, request: Request, user_id: UserId) -> Response:
    sound = await _voice(request).say(user_id, body.text, body.language)
    return Response(sound, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
