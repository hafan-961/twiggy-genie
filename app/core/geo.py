"""Cities, distance and delivery ETA."""

import math

from app.core.errors import AppError

SPEED_KMH = 20
CITIES = ("Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune")
CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "madras": "Chennai",
    "new delhi": "Delhi",
    "bombay": "Mumbai",
    "poona": "Pune",
}


def canonical_city(city: str) -> str:
    key = city.strip().lower()
    for name in CITIES:
        if key == name.lower():
            return name
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    raise AppError("UNKNOWN_CITY", f"We deliver only in: {', '.join(CITIES)}.")


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line (haversine) distance."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((phi2 - phi1) / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(a))


def eta_minutes(prep_minutes: int, km: float) -> int:
    """Prep time plus travel time, rounded up so "within 30 minutes" is never optimistic."""
    return math.ceil(prep_minutes + km / SPEED_KMH * 60)
