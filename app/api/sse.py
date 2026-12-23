"""Server-Sent Events: one response that stays open and sends JSON events as they happen."""

import json
from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse


def event_stream(events: AsyncIterator[dict]) -> StreamingResponse:
    async def lines() -> AsyncIterator[str]:
        async for event in events:
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        lines(),
        media_type="text/event-stream",
        # Proxies must pass each event on at once, not collect them.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
