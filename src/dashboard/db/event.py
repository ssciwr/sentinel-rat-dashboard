"""CRUD helpers for the event table, and the grouping of images into events"""

import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from dashboard.db.crud import CRUDBase

from .data_model import Event


def parse_seconds(name: str, default: float) -> timedelta:
    """Return the number of seconds in an environment variable as a timedelta,
    `default` if it is not set or empty.
    Raises ValueError if it is not a number of 0 or more."""

    value = os.getenv(name, "").strip()
    if not value:
        return timedelta(seconds=default)
    try:
        seconds = float(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number of seconds, got {value!r}") from exc
    if seconds < 0:
        raise ValueError(f"{name} must not be negative, got {value!r}")
    return timedelta(seconds=seconds)


# longest gap between two images of a species that are still part of the same event
EVENT_GAP = parse_seconds("EVENT_GAP_SECONDS", 30 * 60)

# duration of an event whose images were all taken at the same time, e.g. one image
SINGLE_IMAGE_EVENT_LENGTH = parse_seconds("SINGLE_IMAGE_EVENT_LENGTH_SECONDS", 30)


@dataclass(frozen=True)
class EventPart:
    """Classifications of one species (and detection model) in an image, or in an
    event that has been stored already; parts close enough in time are merged into
    events. A classification is the winning one of a detection, or a species set by a
    user, see _image_species in analysis_result.py."""

    start_time: datetime
    end_time: datetime
    image_count: int
    taxonomy_count: int
    # highest number of the species in a single image (MaxN)
    max_n: int
    confidence_sum: float

    @classmethod
    def of_image(cls, captured_at: datetime, confidences: list[float]) -> "EventPart":
        """The part of an image with the confidences of its classifications of a
        species."""

        return cls(
            start_time=captured_at,
            end_time=captured_at,
            image_count=1,
            taxonomy_count=len(confidences),
            # the maximum over one image is its count; merging keeps the highest
            max_n=len(confidences),
            confidence_sum=sum(confidences),
        )

    @classmethod
    def of_event(cls, event: Event) -> "EventPart":
        """The part of an event that has been stored already."""

        return cls(
            start_time=event.start_time,
            end_time=event.end_time,
            image_count=event.image_count,
            taxonomy_count=event.taxonomy_count,
            max_n=event.max_n,
            confidence_sum=event.avg_confidence * event.taxonomy_count,
        )

    def merged_with(self, other: "EventPart") -> "EventPart":
        return EventPart(
            start_time=min(self.start_time, other.start_time),
            end_time=max(self.end_time, other.end_time),
            image_count=self.image_count + other.image_count,
            taxonomy_count=self.taxonomy_count + other.taxonomy_count,
            max_n=max(self.max_n, other.max_n),
            confidence_sum=self.confidence_sum + other.confidence_sum,
        )

    @property
    def duration(self) -> timedelta:
        if self.end_time == self.start_time:
            return SINGLE_IMAGE_EVENT_LENGTH
        return self.end_time - self.start_time


def merge_into_events(
    parts: Iterable[EventPart], gap: timedelta | None = None
) -> list[EventPart]:
    """Merge the parts of one species and detection model into events, oldest first:
    a part starting at most `gap` (defaults to EVENT_GAP) after the end of the event
    before it belongs to that event."""

    gap = EVENT_GAP if gap is None else gap
    events: list[EventPart] = []
    for part in sorted(parts, key=lambda part: part.start_time):
        if events and part.start_time - events[-1].end_time <= gap:
            events[-1] = events[-1].merged_with(part)
        else:
            events.append(part)
    return events


class EventCRUD(CRUDBase[Event]):
    """CRUD helper for the event table"""

    def __init__(self):
        super().__init__(Event)

    def get_by_analysis_day(
        self, session: Session, analysis_day_id: int
    ) -> list[Event]:
        """Return the events of an analysis day, ordered by detection model, species
        and start time."""

        statement = (
            select(Event)
            .where(Event.analysis_day_id == analysis_day_id)
            .order_by(Event.det_model_id, Event.taxonomy_id, Event.start_time)
            .execution_options(populate_existing=True)
        )
        return list(session.scalars(statement).all())


# create instance of EventCRUD to be used in other modules
event_crud = EventCRUD()
