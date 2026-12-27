"""The chat stream for the web app (Server-Sent Events)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import Db, RateLimit, UserId, request_token
from app.api.moment import SetMoment, moment_for
from app.api.sse import event_stream
from app.core import cart, memory, orders
from app.core.conversations import open_conversation
from app.core.errors import AppError
from app.core.names import first_name
from app.db.models import User

router = APIRouter(prefix="/api")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = Field(None, max_length=64)
    moment: SetMoment | None = None  # only for the evals


# Each message costs model calls, so this is limited.
@router.post("/chat", dependencies=[Depends(RateLimit(20))])
async def chat(body: ChatIn, request: Request, user_id: UserId, sessions: Db) -> StreamingResponse:
    genie = request.app.state.genie
    if genie is None:
        raise AppError("GENIE_UNAVAILABLE", "Chat isn't set up on this server yet.")
    async with sessions() as session, session.begin():
        conversation_id = await open_conversation(session, user_id, body.conversation_id)
        user = await session.get_one(User, user_id)
        name = first_name(user.name)
        moment = await moment_for(request.app, session, user, body.moment)
        known, habits = (
            await memory.load(session, user_id),
            await orders.often_ordered(session, user_id),
        )
        memories = memory.Memories(sessions, user_id, known, habits)
    if conversation_id != body.conversation_id:
        await cart.forget_earlier_limit(sessions, user_id)
    token = request_token(request)

    async def events():
        yield {"type": "start", "conversation_id": conversation_id}
        async for event in genie.run(token, conversation_id, body.message, memories, name, moment):
            yield event

    return event_stream(events())
