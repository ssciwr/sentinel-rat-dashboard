"""Tests of the constraints of analysis_day."""

import pytest
from sqlalchemy.exc import IntegrityError

from dashboard.db import analysis_day_crud, camera_crud


def test_day_without_images_is_allowed(
    get_session, analysis_day_data, created_analysis_day
):
    created_analysis_day()

    day = analysis_day_crud.add(get_session, **analysis_day_data["create_another"])

    assert day.image_count == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"image_count": -1},
        {"det_threshold": 1.5},
        {"clas_threshold": -0.1},
        {"camera_id": None},
        {"start_time": None},
    ],
)
def test_analysis_day_refuses_invalid_values(
    get_session, analysis_day_data, created_camera, changes
):
    created_camera()
    data = analysis_day_data["create"] | changes

    with pytest.raises(IntegrityError):
        analysis_day_crud.add(get_session, **data)
    get_session.rollback()


def test_analysis_day_is_unique_per_camera_and_start(
    get_session, analysis_day_data, created_analysis_day
):
    created_analysis_day()
    duplicate = analysis_day_data["create"] | {"image_count": 3}

    with pytest.raises(IntegrityError):
        analysis_day_crud.add(get_session, **duplicate)
    get_session.rollback()


def test_deleting_a_camera_deletes_its_analysis_days(
    get_session, created_multi_analysis_days
):
    days = created_multi_analysis_days()

    assert camera_crud.delete(get_session, days[0].camera_id)

    assert analysis_day_crud.select(get_session) == []
