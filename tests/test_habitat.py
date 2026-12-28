"""Tests of the field, habitat_event_type and habitat_event tables."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from dashboard.db import (
    camera_crud,
    field_crud,
    habitat_event_crud,
    habitat_event_type_crud,
)
from dashboard.db.data_model import Camera, Field

# a square field around (8.65, 49.45), and one next to it
NORTH_FIELD = "SRID=4326;POLYGON((8.6 49.4, 8.7 49.4, 8.7 49.5, 8.6 49.5, 8.6 49.4))"
SOUTH_FIELD = "SRID=4326;POLYGON((8.6 49.3, 8.7 49.3, 8.7 49.4, 8.6 49.4, 8.6 49.3))"

START = datetime(2026, 4, 1, tzinfo=UTC)


@pytest.fixture
def fields(get_session):
    return (
        field_crud.add(get_session, name="North field", boundary=NORTH_FIELD),
        field_crud.add(get_session, name="South field", boundary=SOUTH_FIELD),
    )


@pytest.fixture
def event_types(get_session):
    return (
        habitat_event_type_crud.add(get_session, name="cultivation"),
        habitat_event_type_crud.add(get_session, name="harvesting"),
    )


@pytest.fixture
def events(get_session, fields, event_types):
    """Cultivation and harvesting on both fields."""

    return [
        habitat_event_crud.add(
            get_session,
            field_id=field.id,
            event_type_id=event_type.id,
            start_time=START,
            end_time=START + timedelta(days=7),
        )
        for field in fields
        for event_type in event_types
    ]


def test_a_camera_watches_the_field_that_covers_it(get_session, fields):
    camera = camera_crud.add(get_session, name="CAM01", location=(8.65, 49.45))

    statement = (
        select(Field.name)
        .join(Camera, func.ST_Covers(Field.boundary, Camera.location))
        .where(Camera.id == camera.id)
    )

    assert get_session.execute(statement).scalars().all() == ["North field"]


def test_a_field_keeps_its_boundary(get_session, fields):
    statement = select(
        func.ST_Equals(Field.boundary, func.ST_GeomFromEWKT(NORTH_FIELD)),
        func.ST_SRID(Field.boundary),
    ).where(Field.id == fields[0].id)

    assert get_session.execute(statement).one() == (True, 4326)


def test_a_field_name_is_unique(get_session, fields):
    with pytest.raises(IntegrityError, match="field_name_key"):
        field_crud.add(get_session, name="North field", boundary=SOUTH_FIELD)
    get_session.rollback()


def test_a_field_boundary_is_a_polygon(get_session):
    with pytest.raises(DBAPIError, match="does not match column type"):
        field_crud.add(
            get_session, name="Point", boundary="SRID=4326;POINT(8.65 49.45)"
        )
    get_session.rollback()


def test_an_event_type_name_is_unique(get_session, event_types):
    with pytest.raises(IntegrityError, match="habitat_event_type_name_key"):
        habitat_event_type_crud.add(get_session, name="harvesting")
    get_session.rollback()


@pytest.mark.parametrize("length", [timedelta(), timedelta(days=-1)])
def test_refuse_event_with_endtime_not_after_starttime(
    get_session, fields, event_types, length
):
    data = {
        "field_id": fields[0].id,
        "event_type_id": event_types[0].id,
        "start_time": START,
        "end_time": START + length,
    }

    with pytest.raises(IntegrityError, match="ck_habitat_event_period"):
        habitat_event_crud.add(get_session, **data)
    get_session.rollback()


def test_an_event_is_unique_per_field_type_and_start(get_session, events):
    duplicate = {
        "field_id": events[0].field_id,
        "event_type_id": events[0].event_type_id,
        "start_time": START,
        "end_time": START + timedelta(days=1),
    }

    with pytest.raises(IntegrityError, match="uq_habitat_event"):
        habitat_event_crud.add(get_session, **duplicate)
    get_session.rollback()


def test_deleting_a_field_deletes_its_events(get_session, fields, events):
    assert field_crud.delete(get_session, fields[0].id)

    assert {event.field_id for event in habitat_event_crud.select(get_session)} == {
        fields[1].id
    }


def test_deleting_an_event_type_deletes_its_events(get_session, event_types, events):
    assert habitat_event_type_crud.delete(get_session, event_types[0].id)

    assert {
        event.event_type_id for event in habitat_event_crud.select(get_session)
    } == {event_types[1].id}


def test_deleting_in_sql_deletes_the_events(get_session, fields, event_types, events):
    get_session.execute(text("DELETE FROM field WHERE name = 'North field'"))
    get_session.execute(
        text("DELETE FROM habitat_event_type WHERE name = 'cultivation'")
    )
    get_session.commit()

    (event,) = habitat_event_crud.select(get_session)
    assert (event.field_id, event.event_type_id) == (fields[1].id, event_types[1].id)


# --- get_camera_habitat_events ---


@pytest.fixture
def season(get_session, fields, event_types):
    """Events of both fields, and a camera in the North field."""

    north, south = fields
    cultivation, harvesting = event_types

    def add(field, event_type, start, days):
        return habitat_event_crud.add(
            get_session,
            field_id=field.id,
            event_type_id=event_type.id,
            start_time=start,
            end_time=start + timedelta(days=days),
        )

    return {
        "camera": camera_crud.add(get_session, name="CAM01", location=(8.65, 49.45)),
        # North field: cultivation in March, harvesting from START and in September
        "cultivation": add(north, cultivation, START - timedelta(days=31), 14),
        "harvesting": add(north, harvesting, START, 7),
        "autumn harvesting": add(north, harvesting, START + timedelta(days=153), 4),
        # South field
        "south harvesting": add(south, harvesting, START, 7),
    }


def get_events(session, camera, start_time, end_time, tz=None):
    return habitat_event_crud.get_camera_habitat_events(
        session, camera_id=camera.id, start_time=start_time, end_time=end_time, tz=tz
    )


def test_the_events_of_the_field_of_the_camera_are_returned_in_order(
    get_session, season
):
    events = get_events(
        get_session,
        season["camera"],
        START - timedelta(days=60),
        START + timedelta(days=200),
    )

    assert [event.id for event in events] == [
        season["cultivation"].id,
        season["harvesting"].id,
        season["autumn harvesting"].id,
    ]
    # the field and type are loaded with the events
    assert [(event.field.name, event.event_type.name) for event in events] == [
        ("North field", "cultivation"),
        ("North field", "harvesting"),
        ("North field", "harvesting"),
    ]


@pytest.mark.parametrize(
    "start_offset, end_offset, expected",
    [
        # within the event
        (timedelta(days=2), timedelta(days=3), ["harvesting"]),
        # the event starts before the period and ends within it
        (timedelta(days=5), timedelta(days=30), ["harvesting"]),
        # the event starts within the period and ends after it
        (timedelta(days=-3), timedelta(days=1), ["harvesting"]),
        # the period ends when the event starts, or starts when the event ends
        (timedelta(days=-3), timedelta(), []),
        (timedelta(days=7), timedelta(days=30), []),
    ],
)
def test_events_overlapping_the_period_are_returned(
    get_session, season, start_offset, end_offset, expected
):
    events = get_events(
        get_session, season["camera"], START + start_offset, START + end_offset
    )

    names = {event.id: name for name, event in season.items() if name != "camera"}
    assert [names[event.id] for event in events] == expected


def test_a_camera_on_the_edge_of_two_fields_gets_the_events_of_both(
    get_session, season
):
    camera = camera_crud.add(get_session, name="CAM02", location=(8.65, 49.4))

    events = get_events(get_session, camera, START, START + timedelta(days=1))

    assert {event.field.name for event in events} == {"North field", "South field"}


def test_a_camera_in_no_field_has_no_events(get_session, season):
    camera = camera_crud.add(get_session, name="CAM02", location=(9.0, 49.45))

    assert get_events(get_session, camera, START, START + timedelta(days=1)) == []


def test_the_field_follows_the_current_location_of_the_camera(get_session, season):
    camera_crud.update(
        get_session, season["camera"].id, location="SRID=4326;POINT(8.65 49.35)"
    )

    events = get_events(get_session, season["camera"], START, START + timedelta(days=1))

    assert [event.id for event in events] == [season["south harvesting"].id]


def test_a_period_without_timezone_is_taken_in_tz(get_session, season):
    # 05:00 to 05:20 on the day of START: in UTC it is within the harvesting, in
    # Sri Lanka (UTC+5:30) it is before it starts
    start, end = datetime(2026, 4, 1, 5), datetime(2026, 4, 1, 5, 20)

    assert [
        event.id
        for event in get_events(get_session, season["camera"], start, end, "UTC")
    ] == [season["harvesting"].id]
    assert get_events(get_session, season["camera"], start, end, "Asia/Colombo") == []


def test_a_period_ending_before_it_starts_is_refused(get_session, season):
    camera_id = season["camera"].id
    end_time = START - timedelta(days=1)

    with pytest.raises(ValueError, match="must not be before"):
        habitat_event_crud.get_camera_habitat_events(
            get_session, camera_id=camera_id, start_time=START, end_time=end_time
        )
