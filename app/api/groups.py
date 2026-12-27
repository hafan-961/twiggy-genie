"""Group orders. The host's routes need their login. A guest's need the secret they got when they
joined, which is good for nothing else. All rules live in app/core/groups.py.

The link's token and the secret come in the body or a header, never in an address: those get logged.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from pydantic import AfterValidator, BaseModel, Field

from app.api.deps import Config, Db, RateLimit, UserId
from app.core import groups
from app.core.errors import AppError
from app.core.names import check_name
from app.core.schemas import GroupDish, GroupView, GuestView, Invitation
from app.db.session import read_only

router = APIRouter(prefix="/api")

LONGEST_NAME = 20
Link = Annotated[str, Field(min_length=1, max_length=64)]
GuestName = Annotated[str, Field(max_length=LONGEST_NAME), AfterValidator(check_name)]


class NewLink(BaseModel):
    link: str
    group: GroupView


class LinkIn(BaseModel):
    link: Link


class JoinIn(LinkIn):
    name: GuestName


class Joined(BaseModel):
    secret: str
    view: GuestView


class MineIn(BaseModel):
    dish_id: str = Field(pattern=r"^[A-Za-z]\d{1,8}$")
    quantity: int = Field(ge=0, le=groups.MOST_PIECES)


class DoneIn(BaseModel):
    done: bool


# --- the host ---


@router.get("/group")
async def view_group(user_id: UserId, sessions: Db) -> GroupView | None:
    return await groups.view(sessions, user_id)


@router.post("/group", status_code=201, dependencies=[Depends(RateLimit(20))])
async def share_cart(user_id: UserId, sessions: Db) -> NewLink:
    link, group = await groups.start(sessions, user_id)
    return NewLink(link=link, group=group)


@router.delete("/group", status_code=204)
async def stop_sharing(user_id: UserId, sessions: Db) -> None:
    await groups.stop(sessions, user_id)


# --- the guests. Friends often share one address, such as an office's, so a guest's own limits
# are counted for each guest, and the one for the address leaves room for a full group. ---

ENTRY = Depends(RateLimit(40))
VISITS = Depends(RateLimit(300))
CHANGES = RateLimit(60)
MENUS = RateLimit(10)


async def current_guest_id(
    sessions: Db, x_group_guest: Annotated[str, Header(max_length=64)] = ""
) -> int:
    async with read_only(sessions) as session:
        if guest_id := await groups.guest_id_for_secret(session, x_group_guest):
            return guest_id
    # Not UNAUTHORIZED: that would log out a user who has this page open.
    raise AppError("GROUP_ENDED", groups.ENDED)


GuestId = Annotated[int, Depends(current_guest_id)]


@router.post("/join/look", dependencies=[ENTRY])
async def look_at_invitation(body: LinkIn, sessions: Db) -> Invitation:
    return await groups.invitation(sessions, body.link)


@router.post("/join", status_code=201, dependencies=[ENTRY])
async def join_group(body: JoinIn, sessions: Db) -> Joined:
    secret, view = await groups.join(sessions, body.link, body.name)
    return Joined(secret=secret, view=view)


@router.get("/join/cart", dependencies=[VISITS])
async def view_shared_cart(guest_id: GuestId, sessions: Db) -> GuestView:
    return await groups.guest_view(sessions, guest_id)


@router.get("/join/dishes", dependencies=[VISITS])
async def list_group_dishes(
    request: Request, guest_id: GuestId, sessions: Db, settings: Config
) -> list[GroupDish]:
    MENUS.count(request, f"guest {guest_id}")
    return await groups.guest_dishes(sessions, guest_id, enforce_hours=settings.enforce_hours)


@router.put("/join/items", dependencies=[VISITS])
async def change_my_dishes(
    request: Request, body: MineIn, guest_id: GuestId, sessions: Db, settings: Config
) -> GuestView:
    CHANGES.count(request, f"guest {guest_id}")
    return await groups.set_mine(
        sessions, guest_id, **body.model_dump(), enforce_hours=settings.enforce_hours
    )


@router.put("/join/done", dependencies=[VISITS])
async def say_done(request: Request, body: DoneIn, guest_id: GuestId, sessions: Db) -> GuestView:
    CHANGES.count(request, f"guest {guest_id}")
    return await groups.say_done(sessions, guest_id, body.done)
