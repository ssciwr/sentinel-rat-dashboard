"""CRUD helpers for the field, habitat_event_type and habitat_event tables"""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager

from dashboard.db.crud import CRUDBase

from . import utils
from .analysis_result import _zone
from .data_model import Camera, Field, HabitatEvent, HabitatEventType


class FieldCRUD(CRUDBase[Field]):
    """CRUD helper for the field table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(Field)


# create instance of FieldCRUD to be used in other modules
field_crud = FieldCRUD()


class HabitatEventTypeCRUD(CRUDBase[HabitatEventType]):
    """CRUD helper for the habitat_event_type table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(HabitatEventType)


# create instance of HabitatEventTypeCRUD to be used in other modules
habitat_event_type_crud = HabitatEventTypeCRUD()


class HabitatEventCRUD(CRUDBase[HabitatEvent]):
    """CRUD helper for the habitat_event table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(HabitatEvent)

    def get_camera_habitat_events(
        self,
        session: Session,
        *,
        camera_id: int,
        start_time: datetime,
        end_time: datetime,
        tz: str | ZoneInfo | None = None,
    ) -> list[HabitatEvent]:
        """Return the habitat events that happened within a period of time in the
        field of a camera.

        The field of the camera is the one whose boundary covers the current
        location of the camera, including its edge; a camera in no field has no
        events.

        An event happened within the period if it overlaps it: it started
        before end_time and ended after start_time, so an event that started before
        the period or ends after it is included too.

        The events are returned with their field and event_type loaded, ordered by
        start_time, then end_time. A start_time or end_time without a timezone is
        taken in tz, which defaults to ANALYSIS_TZ.

        Raises ValueError if end_time is before start_time."""

        zone = _zone(tz)
        start_time = utils.with_zone(start_time, zone)
        end_time = utils.with_zone(end_time, zone)
        if end_time < start_time:
            raise ValueError(
                f"end_time {end_time} must not be before start_time {start_time}"
            )

        statement = (
            select(HabitatEvent)
            .join(HabitatEvent.field)
            .join(HabitatEvent.event_type)
            .join(Camera, func.ST_Covers(Field.boundary, Camera.location))
            .options(
                contains_eager(HabitatEvent.field),
                contains_eager(HabitatEvent.event_type),
            )
            .where(
                Camera.id == camera_id,
                HabitatEvent.start_time < end_time,
                HabitatEvent.end_time > start_time,
            )
            .order_by(HabitatEvent.start_time, HabitatEvent.end_time, HabitatEvent.id)
        )
        return list(session.execute(statement).scalars().all())


# create instance of HabitatEventCRUD to be used in other modules
habitat_event_crud = HabitatEventCRUD()
