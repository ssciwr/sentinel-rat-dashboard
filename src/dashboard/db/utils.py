from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

CRS = 4326
STR_POINT = "SRID={};POINT({} {})"


def normalize_location(location: Any) -> str:
    """Convert a location to a string in the format 'SRID=4326;POINT(lon lat)'."""

    if isinstance(location, str) and location.startswith("SRID="):
        return location

    try:
        lon, lat = location
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Invalid location: {location}. Must be a string or a (lon, lat) tuple."
        ) from exc

    return STR_POINT.format(CRS, lon, lat)


def location_to_text(session, table, row_id):
    statement = select(func.ST_AsEWKT(table.location)).where(table.id == row_id)
    return session.execute(statement).scalar_one()


def with_zone(moment: datetime, zone: ZoneInfo) -> datetime:
    """A time without a timezone taken in zone; a time with one is kept."""

    return moment.replace(tzinfo=zone) if moment.tzinfo is None else moment


def commit(session: Session) -> None:
    """Commit the session, rolling back on error."""
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
