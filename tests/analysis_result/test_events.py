"""Tests of how the daily analysis groups images into events and summarizes them."""

from datetime import timedelta

import pytest

from dashboard.db import daily_analysis_result_crud
from dashboard.db import event as event_module
from dashboard.db.event import parse_seconds

from .helpers import (
    DAY,
    add_detection,
    add_detection_correction,
    add_image,
    at,
    compute,
    day_events,
    day_image_counts,
    day_summaries,
    detection_totals,
)

NEXT_DAY = DAY + timedelta(days=1)


def _image_with(session, setup, captured_at, taxonomy, *confidences, **kwargs):
    """Add an image with one detection of the taxonomy per confidence."""
    image = add_image(session, setup, captured_at, **kwargs)
    detections = [
        add_detection(session, setup, image, [(taxonomy, confidence)])
        for confidence in confidences
    ]
    return image, detections


def test_images_close_in_time_form_one_event(get_session, setup):
    _image_with(get_session, setup, at(20), setup.rat, 0.8, 0.6)
    # exactly EVENT_GAP (30 minutes) after the image before: the same event
    _image_with(get_session, setup, at(20, 30), setup.rat, 0.7, 0.7, 0.7)
    _image_with(get_session, setup, at(20, 40), setup.rat, 0.9)
    # 31 minutes later: a new event
    _image_with(get_session, setup, at(21, 11), setup.rat, 0.5)

    compute(get_session)

    det, rat = setup.det_model.id, setup.rat.id
    assert day_events(get_session) == [
        # MaxN is 3, the average is over all 6 detections
        (det, rat, at(20), at(20, 40), timedelta(minutes=40), 3, 6, 3, 4.4 / 6),
        # an event of one image lasts SINGLE_IMAGE_EVENT_LENGTH (30 seconds)
        (det, rat, at(21, 11), at(21, 11), timedelta(seconds=30), 1, 1, 1, 0.5),
    ]
    assert day_summaries(get_session) == {
        (setup.camera1.id, det, rat): (
            2,
            timedelta(minutes=40, seconds=30),
            at(20),  # the longest event
            at(20),  # the event with the highest MaxN
        )
    }
    # both events count the same, although the first one has more detections
    (result,) = daily_analysis_result_crud.select(get_session)
    assert result.avg_confidence == pytest.approx((4.4 / 6 + 0.5) / 2)


def test_gap_is_measured_between_images_of_the_species(get_session, setup):
    _image_with(get_session, setup, at(20), setup.rat, 0.8)
    # neither an image of another species nor one without results joins the rats
    _image_with(get_session, setup, at(20, 20), setup.mouse, 0.6)
    add_image(get_session, setup, at(20, 25))
    _image_with(get_session, setup, at(20, 45), setup.rat, 0.8)

    compute(get_session)

    det = setup.det_model.id
    assert [event[:3] for event in day_events(get_session)] == [
        (det, setup.rat.id, at(20)),
        (det, setup.rat.id, at(20, 45)),
        (det, setup.mouse.id, at(20, 20)),
    ]


def test_events_are_separate_per_detection_model(get_session, setup):
    image = add_image(get_session, setup, at(20))
    add_detection(get_session, setup, image, [(setup.rat, 0.6)])
    add_detection(get_session, setup, image, [(setup.rat, 0.8)], setup.det_model2)

    compute(get_session)

    assert [event[:2] for event in day_events(get_session)] == [
        (setup.det_model.id, setup.rat.id),
        (setup.det_model2.id, setup.rat.id),
    ]
    assert len(day_summaries(get_session)) == 2


def test_events_are_cut_at_the_end_of_the_day(get_session, setup):
    # 20 minutes apart, but on both sides of noon (ANALYSIS_TIME)
    _image_with(get_session, setup, at(11, 50, NEXT_DAY), setup.rat, 0.8)
    _image_with(get_session, setup, at(12, 10, NEXT_DAY), setup.rat, 0.8)

    compute(get_session)
    compute(get_session, day=NEXT_DAY)

    assert [event[2:4] for event in day_events(get_session)] == [
        (at(11, 50, NEXT_DAY), at(11, 50, NEXT_DAY))
    ]
    assert [event[2:4] for event in day_events(get_session, day=NEXT_DAY)] == [
        (at(12, 10, NEXT_DAY), at(12, 10, NEXT_DAY))
    ]


def test_day_without_events_has_only_its_analysis_day(get_session, setup):
    image = add_image(get_session, setup, at(20))
    add_detection(get_session, setup, image)  # not classified

    compute(get_session)

    assert day_image_counts(get_session) == {setup.camera1.id: 1}
    assert day_events(get_session) == []
    assert day_summaries(get_session) == {}


def test_late_image_joins_two_events(get_session, setup):
    _image_with(get_session, setup, at(20), setup.rat, 0.8)
    _image_with(get_session, setup, at(21), setup.rat, 0.6)
    compute(get_session)
    assert len(day_events(get_session)) == 2

    _image_with(get_session, setup, at(20, 30), setup.rat, 0.7, 0.7)
    compute(get_session)

    det, rat = setup.det_model.id, setup.rat.id
    merged = [(det, rat, at(20), at(21), timedelta(hours=1), 3, 4, 2, 0.7)]
    assert day_events(get_session) == merged
    assert day_summaries(get_session) == {
        (setup.camera1.id, det, rat): (1, timedelta(hours=1), at(20), at(20))
    }

    # the same events as when the day is rebuilt from all of its images
    compute(get_session, recompute=True)
    assert day_events(get_session) == merged


def test_late_image_without_results_keeps_the_events(get_session, setup):
    _image_with(get_session, setup, at(20), setup.rat, 0.8)
    compute(get_session)
    events = day_events(get_session)

    add_image(get_session, setup, at(20, 10))
    compute(get_session)

    assert day_events(get_session) == events
    assert day_image_counts(get_session) == {setup.camera1.id: 2}


def test_most_active_and_most_busy_events(get_session, setup):
    # the longest event
    _image_with(get_session, setup, at(20), setup.rat, 0.8)
    _image_with(get_session, setup, at(20, 20), setup.rat, 0.8)
    # the event with the most rats in one image
    _image_with(get_session, setup, at(22), setup.rat, 0.8, 0.8, 0.8)
    # as long and as busy as another one, but later
    _image_with(get_session, setup, at(23), setup.rat, 0.8, 0.8, 0.8)

    compute(get_session)

    assert day_summaries(get_session) == {
        (setup.camera1.id, setup.det_model.id, setup.rat.id): (
            3,
            timedelta(minutes=21),  # 20 minutes + 30 seconds + 30 seconds
            at(20),  # most active event (longest)
            at(22),  # most busy event (highest MaxN)
        )
    }


def test_correction_can_split_an_event(get_session, setup):
    _image_with(get_session, setup, at(20), setup.rat, 0.8)
    middle, (detection,) = _image_with(get_session, setup, at(20, 25), setup.rat, 0.8)
    _image_with(get_session, setup, at(20, 50), setup.rat, 0.8)
    compute(get_session)
    assert len(day_events(get_session)) == 1

    # without the rat in the middle, the images are 50 minutes apart
    add_detection_correction(get_session, setup, middle, detection, action="remove")

    assert [event[2] for event in day_events(get_session)] == [at(20), at(20, 50)]
    assert detection_totals(get_session) == {
        (setup.camera1.id, setup.det_model.id, setup.rat.id): (2, 0.8)
    }


def test_event_gap_and_single_image_length_can_be_changed(
    get_session, setup, monkeypatch
):
    monkeypatch.setattr(event_module, "EVENT_GAP", timedelta(minutes=10))
    monkeypatch.setattr(event_module, "SINGLE_IMAGE_EVENT_LENGTH", timedelta())
    _image_with(get_session, setup, at(20), setup.rat, 0.8)
    _image_with(get_session, setup, at(20, 15), setup.rat, 0.8)

    compute(get_session)

    assert [event[2:5] for event in day_events(get_session)] == [
        (at(20), at(20), timedelta()),
        (at(20, 15), at(20, 15), timedelta()),
    ]


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, 30), ("", 30), (" 90 ", 90), ("0", 0), ("1.5", 1.5)],
)
def test_parse_seconds(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("SOME_SECONDS", raising=False)
    else:
        monkeypatch.setenv("SOME_SECONDS", value)

    assert parse_seconds("SOME_SECONDS", 30) == timedelta(seconds=expected)


@pytest.mark.parametrize("value", ["soon", "-1"])
def test_parse_seconds_refuses_invalid_values(monkeypatch, value):
    monkeypatch.setenv("SOME_SECONDS", value)

    with pytest.raises(ValueError, match="SOME_SECONDS"):
        parse_seconds("SOME_SECONDS", 30)
