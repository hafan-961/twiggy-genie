"""The chat stream for the web app (Server-Sent Events)."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import Db, RateLimit, UserId, request_token
from app.api.sse import event_stream
from app.core.conversations import open_conversation
from app.core.errors import AppError
from app.core.names import first_name
from app.db.models import User

router = APIRouter(prefix="/api")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = Field(None, max_length=64)


# Each message costs model calls, so this is limited.
@router.post("/chat", dependencies=[Depends(RateLimit(20))])
async def chat(body: ChatIn, request: Request, user_id: UserId, sessions: Db) -> StreamingResponse:
    genie = request.app.state.genie
    if genie is None:
        raise AppError("GENIE_UNAVAILABLE", "Chat isn't set up on this server yet.")
    async with sessions() as session, session.begin():
        conversation_id = await open_conversation(session, user_id, body.conversation_id)
        name = first_name((await session.get_one(User, user_id)).name)
    token = request_token(request)

    async def events():
        yield {"type": "start", "conversation_id": conversation_id}
        async for event in genie.run(token, conversation_id, body.message, name):
            yield event

    return event_stream(events())
