"""Tests of the links between analysis_day, daily_analysis_result and event."""

from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from dashboard.db import analysis_day_crud, daily_analysis_result_crud, event_crud


def test_day_points_to_its_most_active_and_most_busy_events(
    get_session, created_multi_events
):
    longest, single_image = created_multi_events()
    day = longest.daily_analysis_result

    day.most_active_event = longest
    day.most_busy_event = single_image
    get_session.commit()
    get_session.expire_all()

    day = daily_analysis_result_crud.get(get_session, day.id)
    assert day.most_active_event_id == longest.id
    assert day.most_busy_event_id == single_image.id
    assert [event.id for event in day.events] == [longest.id, single_image.id]
    assert single_image.daily_analysis_result.id == day.id


def test_deleting_a_result_keeps_the_events_of_its_analysis_day(
    get_session, created_multi_events
):
    events = created_multi_events()
    result = events[0].daily_analysis_result
    result.most_active_event = events[0]
    get_session.commit()

    assert daily_analysis_result_crud.delete(get_session, result.id)

    assert [event.id for event in event_crud.select(get_session)] == [
        event.id for event in events
    ]


def test_event_without_result_row_has_no_result(get_session, event_data, created_event):
    created_event()
    other_species = event_data["create"] | {"taxonomy_id": 2}

    event = event_crud.add(get_session, **other_species)

    assert event.daily_analysis_result is None


def test_deleting_an_analysis_day_deletes_its_results_and_events(
    get_session, created_multi_events
):
    events = created_multi_events()
    result = events[0].daily_analysis_result
    result.most_active_event = events[0]
    result.most_busy_event = events[1]
    get_session.commit()

    assert analysis_day_crud.delete(get_session, events[0].analysis_day_id)

    assert daily_analysis_result_crud.select(get_session) == []
    assert event_crud.select(get_session) == []


def test_results_and_events_reach_their_analysis_day(
    get_session, analysis_day_data, created_multi_events
):
    event, _ = created_multi_events()
    result = event.daily_analysis_result

    assert result.analysis_day.id == event.analysis_day.id
    day = event.analysis_day
    assert day.start_time == analysis_day_data["create"]["start_time"]
    assert day.camera_id == analysis_day_data["create"]["camera_id"]
    assert (day.det_threshold, day.clas_threshold) == (0.5, 0.6)


def test_deleting_an_event_clears_the_link_of_its_day(
    get_session, created_multi_events
):
    event, _ = created_multi_events()
    day = event.daily_analysis_result
    day.most_active_event = event
    day.most_busy_event = event
    get_session.commit()

    assert event_crud.delete(get_session, event.id)
    get_session.expire_all()

    day = daily_analysis_result_crud.get(get_session, day.id)
    assert day.most_active_event_id is None
    assert day.most_busy_event_id is None


@pytest.mark.parametrize(
    "changes",
    [
        {"end_time_before_start": True},
        {"max_n": 0},
        {"taxonomy_count": 1},  # fewer than max_n
        {"image_count": 0},
        {"analysis_day_id": None},
    ],
)
def test_event_refuses_invalid_values(
    get_session, event_data, created_daily_analysis_result, changes
):
    created_daily_analysis_result()
    data = event_data["create"] | changes
    if data.pop("end_time_before_start", False):
        data["end_time"] = data["start_time"] - timedelta(seconds=1)

    with pytest.raises(IntegrityError):
        event_crud.add(get_session, **data)
    get_session.rollback()


def test_day_refuses_zero_events(
    get_session, daily_analysis_result_data, created_daily_analysis_result
):
    created_daily_analysis_result()  # the analyzed day, model and taxonomies
    data = daily_analysis_result_data["create_another"] | {"event_count": 0}

    with pytest.raises(IntegrityError):
        daily_analysis_result_crud.add(get_session, **data)
    get_session.rollback()


def test_event_is_unique_per_camera_start_model_and_taxonomy(
    get_session, event_data, created_event
):
    created_event()
    duplicate = event_data["create_another"] | {
        "start_time": event_data["create"]["start_time"],
        "end_time": event_data["create"]["end_time"],
    }

    with pytest.raises(IntegrityError):
        event_crud.add(get_session, **duplicate)
    get_session.rollback()
