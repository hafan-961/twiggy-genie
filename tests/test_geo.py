import pytest

from app.config import normalize_database_url
from app.core import geo
from app.core.errors import AppError


def test_distance():
    # One degree of latitude is about 111 km.
    assert geo.distance_km(12.0, 77.0, 13.0, 77.0) == pytest.approx(111.2, abs=0.1)
    assert geo.distance_km(12.9, 77.6, 12.9, 77.6) == 0


def test_eta_is_prep_plus_travel_rounded_up():
    assert geo.eta_minutes(15, 0) == 15
    assert geo.eta_minutes(10, 5) == 25  # 5 km at 20 km/h is 15 minutes
    assert geo.eta_minutes(10, 0.1) == 11


def test_city_names():
    assert geo.canonical_city(" bangalore ") == "Bengaluru"
    assert geo.canonical_city("MUMBAI") == "Mumbai"
    with pytest.raises(AppError) as error:
        geo.canonical_city("Kolkata")
    assert error.value.code == "UNKNOWN_CITY"


def test_neon_style_url_uses_psycopg():
    url = normalize_database_url("postgresql://u:p@host/db?sslmode=require")
    assert url == "postgresql+psycopg://u:p@host/db?sslmode=require"
