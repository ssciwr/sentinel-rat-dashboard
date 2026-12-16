"""Check editor saves against PostgreSQL and the existing daily analysis."""

from datetime import timedelta
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from dashboard.db import taxonomy_crud
from dashboard.db.analysis_result import DeletedImagesError, daily_analysis_result_crud
from dashboard.db.annotation_data import load_annotation_data, load_image_detections
from dashboard.db.annotations import save_annotation
from dashboard.db.data_model import ClassificationCorrection, DetectionCorrection

from .helpers import (
    BBOX,
    DAY,
    add_detection,
    add_image,
    at,
    compute,
    detection_totals,
)

CORNERS = {"x_min": 0.12, "y_min": 0.18, "x_max": 0.42, "y_max": 0.58}


def correction_count(session, correction_model):
    """AI-Generated.
    Count saved corrections when checking for duplicates or incomplete saves.
    """
    return session.scalar(select(func.count()).select_from(correction_model))


@pytest.fixture
def editor(get_session, setup):
    """AI-Generated.
    Provide the existing rat-to-mouse example with a classified camera image.
    """
    # after noon, when the analysis day DAY starts
    image = add_image(get_session, setup, at(13))
    detection = add_detection(get_session, setup, image, [(setup.rat, 0.9)])
    payload = {
        "app_user_id": setup.user1.id,
        "image_capture_id": image.id,
        "detection_id": str(detection.id),
        "bbox": CORNERS,
        "species": "Mus musculus",
    }
    return SimpleNamespace(
        session=get_session,
        setup=setup,
        image=image,
        detection=detection,
        save=partial(save_annotation, get_session, **payload),
        count=partial(correction_count, get_session),
    )


@pytest.mark.parametrize("event_type", ["bbox_edited", "species_changed"])
def test_repeated_edits_update_the_existing_correction(editor, event_type):
    """AI-Generated. Keep one reviewer correction while preserving the model result."""
    saved = editor.save(event_type=event_type)
    editor.save(event_type=event_type)
    correction = editor.session.scalar(select(DetectionCorrection))
    assert saved["target_id"] == str(editor.detection.id)
    assert editor.count(DetectionCorrection) == 1
    assert correction.corrected_bbox == CORNERS
    assert editor.detection.bbox == BBOX


def test_species_change_rebuilds_daily_counts_and_survives_reopening(editor):
    """AI-Generated. Move a rat count to mouse and read it in a fresh session."""
    compute(editor.session)
    editor.save(event_type="species_changed")
    # the analysis day runs from noon to noon
    next_day = DAY + timedelta(days=1)
    last_frame = add_image(editor.session, editor.setup, at(11, 59, day=next_day))
    add_image(editor.session, editor.setup, at(12, day=next_day))
    add_image(editor.session, editor.setup, at(13), camera=editor.setup.camera2)
    with Session(editor.session.bind) as reopened:
        records = load_annotation_data(
            reopened, editor.image.camera_id, DAY.isoformat()
        )
    assert [frame["image_id"] for frame in records["images"]] == [
        str(editor.image.id),
        str(last_frame.id),
    ]
    assert records["detections"][0]["label"] == "Mus musculus"
    assert (
        editor.detection.species_classifications[0].taxonomy_id == editor.setup.rat.id
    )
    assert list(detection_totals(editor.session).values()) == [(1, 1.0)]


def test_added_detection_can_be_edited_and_removed_without_duplicates(editor):
    """AI-Generated. Reuse the saved ID when editing a box created in the browser."""
    created = editor.save(event_type="bbox_created")
    editor.save(event_type="bbox_edited", detection_id=created["target_id"])
    editor.save(event_type="bbox_deleted", detection_id=created["target_id"])
    correction = editor.session.scalar(select(DetectionCorrection))
    assert editor.count(DetectionCorrection) == 1
    assert correction.action == "remove"
    assert (
        correction.classification_corrections[0].corrected_taxonomy_id
        == editor.setup.mouse.id
    )
    assert len(editor.image.object_detections) == 1


def test_removing_a_model_detection_clears_its_daily_count(editor):
    """AI-Generated. Remove a counted detection while retaining the original row."""
    compute(editor.session)
    assert list(detection_totals(editor.session).values()) == [(1, 0.9)]
    editor.save(event_type="bbox_deleted")
    assert detection_totals(editor.session) == {}
    assert editor.session.scalar(select(DetectionCorrection)).action == "remove"
    assert editor.detection.bbox == BBOX


def test_unknown_species_rolls_back_an_added_box(editor):
    """AI-Generated. Reject a slightly changed species without saving half a correction."""
    with pytest.raises(ValueError, match="species"):
        editor.save(event_type="bbox_created", species="Mus musculus?")
    assert editor.count(DetectionCorrection) == 0
    assert editor.count(ClassificationCorrection) == 0
    assert editor.detection.bbox == BBOX


@pytest.mark.parametrize(
    "invalid",
    [
        {"x_min": -0.1},
        {"x_min": float("inf")},
        {"x_min": float("nan")},
        {"x_min": 0.43},
        {"y_max": 1.1},
        # pixels instead of coordinates relative to the image size
        {"x_min": 12, "y_min": 18, "x_max": 42, "y_max": 58},
    ],
)
def test_invalid_box_does_not_change_saved_data(editor, invalid):
    """AI-Generated. Reject reversed, nonfinite, and outside coordinates."""
    with pytest.raises(ValueError):
        editor.save(event_type="bbox_edited", bbox=CORNERS | invalid)
    assert editor.count(DetectionCorrection) == 0
    assert editor.count(ClassificationCorrection) == 0
    assert editor.detection.bbox == BBOX


def test_detection_from_another_image_is_rejected(editor):
    """AI-Generated. Keep image references intact when an event names the wrong image."""
    other_image = add_image(editor.session, editor.setup, at(10))
    with pytest.raises(ValueError, match="belong"):
        editor.save(event_type="bbox_edited", image_capture_id=other_image.id)
    assert editor.count(DetectionCorrection) == 0
    assert editor.detection.image_capture_id == editor.image.id
    assert editor.detection.bbox == BBOX


def test_recompute_failure_rolls_back_species_and_box_together(editor):
    """AI-Generated. Preserve both tables if daily analysis cannot be updated."""
    recompute = daily_analysis_result_crud
    with (
        patch.object(recompute, "recompute_for_image", side_effect=ValueError),
        pytest.raises(ValueError),
    ):
        editor.save(event_type="species_changed")
    assert editor.count(DetectionCorrection) == 0
    assert editor.count(ClassificationCorrection) == 0
    assert editor.detection.bbox == BBOX


def test_deleted_images_warning_still_saves_the_correction(editor):
    """AI-Generated. Return a warning flag without exposing an internal error."""
    recompute = daily_analysis_result_crud
    error = DeletedImagesError(DAY, editor.setup.camera1.id, 2, 1)
    with patch.object(recompute, "recompute_for_image", side_effect=error):
        saved = editor.save(event_type="species_changed")
    assert saved["analysis_warning"] is True
    assert editor.session.scalar(select(DetectionCorrection)).corrected_bbox == CORNERS
    assert (
        editor.session.scalar(select(ClassificationCorrection)).corrected_taxonomy_id
        == editor.setup.mouse.id
    )


# Keep the model result and the newly added box separately attributed in the editor.
def test_image_detections_include_model_and_added_boxes(editor):
    editor.setup.rat.species = "Rattus rattus"
    editor.session.commit()
    add_detection(editor.session, editor.setup, editor.image)
    added = editor.save(event_type="bbox_created")
    model_row, added_row = load_image_detections(editor.session, editor.image.id)
    assert model_row["detection_id"] == str(editor.detection.id)
    assert (model_row["label"], model_row["origin_type"]) == (
        "Rattus rattus",
        "machine",
    )
    assert added_row["detection_id"] == added["target_id"]
    assert (added_row["label"], added_row["origin_type"]) == ("Mus musculus", "human")
    # both in the format in which sentinel-rat-pipeline stores the boxes
    assert {key: model_row[key] for key in BBOX} == BBOX
    assert {key: added_row[key] for key in CORNERS} == CORNERS


def test_taxon_without_genus_can_be_shown_and_chosen(editor):
    rodent = taxonomy_crud.add(editor.session, order="rodentia", common_name="rodent")
    add_detection(editor.session, editor.setup, editor.image, [(rodent, 0.7)])
    editor.save(event_type="species_changed", species="rodent")
    rows = load_image_detections(editor.session, editor.image.id)
    assert [(row["label"], row["genus_detected"]) for row in rows] == [
        ("rodent", "rodent"),
        ("rodent", "rodent"),
    ]
    correction = editor.session.scalar(select(ClassificationCorrection))
    assert correction.corrected_taxonomy_id == rodent.id


# Mark a model box removed using its original coordinates and omit it on reload.
def test_remove_box_without_resending_coordinates(editor):
    editor.save(event_type="bbox_deleted", bbox=None)
    correction = editor.session.scalar(select(DetectionCorrection))
    assert correction.action == "remove"
    assert correction.corrected_bbox == BBOX
    assert load_image_detections(editor.session, editor.image.id) == []


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"app_user_id": -1}, "active reviewer"),
        ({"image_capture_id": -1}, "image no longer exists"),
        ({"detection_id": "added-999"}, "does not belong"),
        ({"event_type": "bbox_created", "bbox": None}, "bounding box is required"),
    ],
)
# Tests below are AI generated completely for edge cases regarding detection models, detection default,
# annotation modifications. They cover lines of code which we did not have code coverage for:

# Leave the original image annotation intact when the editor sends invalid references.
def test_invalid_annotation_request_leaves_no_correction(editor, overrides, message):
    with pytest.raises(ValueError, match=message):
        editor.save(**({"event_type": "bbox_edited"} | overrides))
    assert editor.count(DetectionCorrection) == 0
    assert editor.count(ClassificationCorrection) == 0
    assert editor.detection.bbox == BBOX


# Use the existing detection model when adding the first box to a frame.
def test_first_box_on_empty_image_has_a_detection_model(editor):
    image = add_image(editor.session, editor.setup, at(10))
    saved = editor.save(event_type="bbox_created", image_capture_id=image.id)
    correction = editor.session.scalar(select(DetectionCorrection))
    assert correction.image_capture_id == image.id
    assert correction.det_model_id == editor.setup.det_model.id
    assert saved["target_id"] == f"added-{correction.new_detection_id}"


# Keep a box unclassified if there is no model classification to correct.
def test_species_change_requires_an_existing_classification(editor):
    detection = add_detection(editor.session, editor.setup, editor.image)
    with pytest.raises(ValueError, match="no species classification"):
        editor.save(event_type="species_changed", detection_id=str(detection.id))
    assert editor.count(DetectionCorrection) == 0
    assert editor.count(ClassificationCorrection) == 0
    assert detection.species_classifications == []


# Leave the image intact when no detection model is available for a new box.
def test_create_box_requires_a_detection_model(
    get_session, created_image, created_app_user
):
    image, user = created_image(), created_app_user()
    with pytest.raises(ValueError, match="No detection model"):
        save_annotation(
            get_session,
            app_user_id=user.id,
            image_capture_id=image.id,
            detection_id="",
            event_type="bbox_created",
            bbox=CORNERS,
            species="Mus musculus",
        )
    assert correction_count(get_session, DetectionCorrection) == 0
    assert correction_count(get_session, ClassificationCorrection) == 0
    assert load_image_detections(get_session, image.id) == []
