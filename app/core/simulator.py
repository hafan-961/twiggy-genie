"""Order status simulator.

Status is worked out from the time since the order was placed, so there is no
background worker to run or restart.
"""

from datetime import datetime, timedelta

STATUSES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = ("PLACED", "ACCEPTED")
CANCELLED = "CANCELLED"
FINAL = ("DELIVERED", CANCELLED)


def timeline(
    placed_at: datetime, cancelled_at: datetime | None, now: datetime, step_seconds: int
) -> list[tuple[str, datetime]]:
    """Every status reached so far, oldest first. Cancelling stops the clock."""
    until = cancelled_at or now
    reached = [
        (status, placed_at + timedelta(seconds=index * step_seconds))
        for index, status in enumerate(STATUSES)
    ]
    # PLACED always counts, even if the database clock is slightly ahead of ours.
    reached = [step for i, step in enumerate(reached) if i == 0 or step[1] <= until]
    if cancelled_at:
        reached.append((CANCELLED, cancelled_at))
    return reached


def clock_seconds(step_seconds: int) -> int:
    """How long the simulated status takes to get from PLACED to DELIVERED."""
    return (len(STATUSES) - 1) * step_seconds


def seconds_to_delivery(placed_at: datetime, now: datetime, step_seconds: int) -> int:
    delivered = placed_at + timedelta(seconds=clock_seconds(step_seconds))
    return max(0, round((delivered - now).total_seconds()))
