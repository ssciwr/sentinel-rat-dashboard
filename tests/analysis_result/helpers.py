"""Helpers to set up images and read results in the tests of the daily analysis."""

from collections import defaultdict
from datetime import date, datetime, time
from itertools import count
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from dashboard.db import (
    analysis_day_crud,
    classification_correction_crud,
    classification_crud,
    daily_analysis_result_crud,
    detection_correction_crud,
    detection_crud,
    event_crud,
    image_crud,
)
from dashboard.db.analysis_result import day_bounds

TZ = "Europe/Berlin"
DAY = date(2026, 10, 1)
BBOX = {"x_min": 0.1, "y_min": 0.1, "x_max": 0.3, "y_max": 0.3}
# a box corrected or added by a user
NEW_BBOX = {"x_min": 0.2, "y_min": 0.2, "x_max": 0.4, "y_max": 0.4}

_image_number = count()


def at(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    """Local time in TZ on a day."""
    return datetime.combine(day, time(hour, minute), tzinfo=ZoneInfo(TZ))


def add_image(session, setup, captured_at, camera=None, **kwargs):
    camera = camera or setup.camera1
    return image_crud.add(
        session,
        camera_id=camera.id,
        image_path=f"{camera.name}_image_{next(_image_number)}.jpg",
        location=(80.6, 7.3),
        captured_at=captured_at,
        **kwargs,
    )


def add_detection(
    session, setup, image, classifications=(), det_model=None, det_confidence=0.9
):
    """Add a detection with (taxonomy, confidence[, model]) classifications."""
    detection = detection_crud.add(
        session,
        image_capture_id=image.id,
        det_model_id=(det_model or setup.det_model).id,
        confidence=det_confidence,
        bbox=BBOX,
        detected_class="animal",
    )
    for taxonomy, confidence, *model in classifications:
        classification_crud.add(
            session,
            object_detection_id=detection.id,
            taxonomy_id=taxonomy.id,
            clas_model_id=(model[0] if model else setup.clas_model).id,
            confidence=confidence,
        )
    return detection


def add_detection_correction(session, setup, image, detection=None, **kwargs):
    defaults = {
        "object_detection_id": detection.id if detection else None,
        "image_capture_id": image.id,
        "det_model_id": setup.det_model.id,
        "app_user_id": setup.user1.id,
        "corrected_bbox": BBOX,
        "corrected_class": "animal",
        "action": "update" if detection else "add",
    }
    return detection_correction_crud.add(session, **(defaults | kwargs))


def add_classification_correction(session, setup, taxonomy, detection, **kwargs):
    defaults = {
        "species_classification_id": detection.species_classifications[0].id,
        "new_obj_det_id": None,
        "app_user_id": setup.user1.id,
        "corrected_taxonomy_id": taxonomy.id,
        "action": "update",
    }
    return classification_correction_crud.add(session, **(defaults | kwargs))


def _analysis_days(session, day=DAY):
    start, _ = day_bounds(day, TZ)
    return analysis_day_crud.get_by_start(session, start)


def _events(session, day=DAY):
    return [
        event
        for analysis_day in _analysis_days(session, day)
        for event in event_crud.get_by_analysis_day(session, analysis_day.id)
    ]


def detection_totals(session, day=DAY):
    """{(camera_id, det_model_id, taxonomy_id): (number of detections, average
    confidence)} over all events of a day."""
    totals = defaultdict(lambda: [0, 0.0])
    for event in _events(session, day):
        total = totals[
            (event.analysis_day.camera_id, event.det_model_id, event.taxonomy_id)
        ]
        total[0] += event.taxonomy_count
        total[1] += event.avg_confidence * event.taxonomy_count
    return {
        key: (count, pytest.approx(confidence_sum / count))
        for key, (count, confidence_sum) in totals.items()
    }


def day_events(session, day=DAY, camera=None):
    """[(det_model_id, taxonomy_id, start_time, end_time, duration, image_count,
    taxonomy_count, max_n, avg_confidence)] of the events of a day (of a
    camera, if given), ordered by detection model, species and start time."""
    return [
        (
            event.det_model_id,
            event.taxonomy_id,
            event.start_time,
            event.end_time,
            event.duration,
            event.image_count,
            event.taxonomy_count,
            event.max_n,
            pytest.approx(event.avg_confidence),
        )
        for event in _events(session, day)
        if camera is None or event.analysis_day.camera_id == camera.id
    ]


def day_summaries(session, day=DAY):
    """{(camera_id, det_model_id, taxonomy_id): (event_count, total_event_duration,
    start of the most active event, start of the most busy event)} of a day."""
    return {
        (
            analysis_day.camera_id,
            result.det_model_id,
            result.taxonomy_id,
        ): (
            result.event_count,
            result.total_event_duration,
            result.most_active_event.start_time,
            result.most_busy_event.start_time,
        )
        for analysis_day in _analysis_days(session, day)
        for result in daily_analysis_result_crud.filter(
            session, analysis_day_id=analysis_day.id
        )
    }


def day_thresholds(session, day=DAY):
    """{camera_id: (det_threshold, clas_threshold)} of the analysis days of a day."""
    return {
        analysis_day.camera_id: (
            analysis_day.det_threshold,
            analysis_day.clas_threshold,
        )
        for analysis_day in _analysis_days(session, day)
    }


def day_image_counts(session, day=DAY):
    """{camera_id: image_count} of the analysis days of a day."""
    return {
        analysis_day.camera_id: analysis_day.image_count
        for analysis_day in _analysis_days(session, day)
    }


def compute(session, day=DAY, **kwargs):
    return daily_analysis_result_crud.compute_daily_results(session, day, TZ, **kwargs)


def count_rows(session, model):
    """Number of rows of a table."""
    return session.scalar(select(func.count()).select_from(model))


def species_counts(session, setup):
    """{taxonomy_id: number of detections} of the day, of camera1 and det_model."""
    return {
        taxonomy_id: count
        for (camera_id, det_model_id, taxonomy_id), (count, _) in detection_totals(
            session
        ).items()
        if camera_id == setup.camera1.id and det_model_id == setup.det_model.id
    }
