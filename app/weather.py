"""The weather in our cities, from Open-Meteo.com (free, no key, CC BY 4.0).

It only ever gets to see the middle of all six cities, in one request: nothing about a user, not
even which city they are in. Nobody waits for it either. What we know is answered straight away,
and a new look runs in the background. Without weather, the time of day has to do.
"""

import asyncio
import logging
import time
from collections.abc import Callable

import httpx

from app.core import moment
from app.core.moment import Weather

logger = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
CENTRES = {
    "Bengaluru": (12.97, 77.59),
    "Chennai": (13.08, 80.27),
    "Delhi": (28.61, 77.21),
    "Hyderabad": (17.39, 78.49),
    "Mumbai": (19.08, 72.88),
    "Pune": (18.52, 73.86),
}
TIMEOUT = 2  # seconds
FRESH = 30 * 60  # seconds. Then we look again,
KEPT = 45 * 60  # and until this old it still counts meanwhile
AFTER_A_FAILURE = 5 * 60


def _read(found: dict) -> Weather:
    now = found["current"]
    feels = float(now["apparent_temperature"])
    if not -60 < feels < 70:
        raise ValueError(feels)
    return moment.weather_of(int(now["weather_code"]), float(now["precipitation"]), feels)


class WeatherNow:
    def __init__(
        self,
        on: bool,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._on, self._clock = on, clock
        self._http = httpx.AsyncClient(timeout=TIMEOUT, transport=transport)
        self._known: dict[str, tuple[float, Weather]] = {}  # city: when, what
        self._next_look = float("-inf")
        self._looking: asyncio.Task | None = None

    def of(self, city: str) -> Weather | None:
        """None if we don't know. Never waits, and never fails."""
        self.look()
        at, weather = self._known.get(city, (float("-inf"), None))
        return weather if self._clock() - at < KEPT else None

    def seconds_left(self, city: str) -> float:
        """How long what we know of a city still counts."""
        at, _ = self._known.get(city, (float("-inf"), None))
        return max(0, at + KEPT - self._clock())

    def look(self) -> None:
        """Ask again in the background, if it's time to."""
        looking = self._looking and not self._looking.done()
        if self._on and not looking and self._clock() >= self._next_look:
            self._looking = asyncio.create_task(self._look())

    async def _look(self) -> None:
        self._next_look = self._clock() + AFTER_A_FAILURE
        places = CENTRES.values()
        asked = {
            "latitude": ",".join(str(lat) for lat, _ in places),
            "longitude": ",".join(str(lng) for _, lng in places),
            "current": "apparent_temperature,precipitation,weather_code",
        }
        try:
            async with asyncio.timeout(TIMEOUT):
                answer = await self._http.get(URL, params=asked)
            answer.raise_for_status()
            found = dict(zip(CENTRES, answer.json(), strict=True))
            read = {city: (self._clock(), _read(each)) for city, each in found.items()}
        except Exception as error:  # the weather is no reason for anything to fail
            logger.warning("No weather (%s)", type(error).__name__)
            return
        self._known = read
        self._next_look = self._clock() + FRESH

    async def close(self) -> None:
        if self._looking:
            self._looking.cancel()
        await self._http.aclose()
