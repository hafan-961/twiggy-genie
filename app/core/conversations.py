"""Chat conversations. Each belongs to one user."""

import secrets

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.models import Conversation


async def open_conversation(
    session: AsyncSession, user_id: int, conversation_id: str | None
) -> str:
    """Return the user's conversation id, starting a new one if none is given.
    Another user's conversation looks like it doesn't exist."""
    if conversation_id is None:
        conversation = Conversation(id=secrets.token_urlsafe(16), user_id=user_id)
        session.add(conversation)
        return conversation.id
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise AppError("NOT_FOUND", "No such conversation.")
    return conversation.id
