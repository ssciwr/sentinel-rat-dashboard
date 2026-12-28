import pytest
from sqlalchemy.exc import IntegrityError

from dashboard.db import (
    classification_correction_crud,
    classification_crud,
    detection_correction_crud,
    detection_crud,
    taxonomy_crud,
)
from dashboard.db.analysis_result import CorrectionDeleteResult
from dashboard.db.data_model import ClassificationCorrection, DetectionCorrection

from .analysis_result.helpers import BBOX, NEW_BBOX, count_rows, species_counts


# tests for ObjectDetectionCRUD
def test_add_object_detection_creates_row(
    created_object_detection, object_detection_data
):
    created_detection = created_object_detection()

    assert created_detection.id is not None
    assert (
        created_detection.image_capture_id
        == object_detection_data["create"]["image_capture_id"]
    )
    assert (
        created_detection.det_model_id
        == object_detection_data["create"]["det_model_id"]
    )
    assert created_detection.confidence == object_detection_data["create"]["confidence"]
    assert created_detection.bbox == object_detection_data["create"]["bbox"]
    assert (
        created_detection.detected_class
        == object_detection_data["create"]["detected_class"]
    )


def test_refuse_direct_update(
    get_session, created_object_detection, object_detection_data
):
    created_detection = created_object_detection()

    with pytest.raises(NotImplementedError):
        detection_crud.update(
            get_session,
            created_detection.id,
            **object_detection_data["update"],
        )


# test for DetectionCorrectionCRUD
def test_add_detection_correction_creates_row(
    created_detection_correction, detection_correction_data
):
    created_correction = created_detection_correction()

    assert created_correction.id is not None
    for field, expected_value in detection_correction_data["create"].items():
        actual_value = getattr(created_correction, field)
        assert actual_value == expected_value
    assert created_correction.new_detection_id is None


def test_add_detection_correction_with_add_action(
    created_multi_detection_corrections, detection_correction_data
):
    multi_corrections = created_multi_detection_corrections()
    created_correction = multi_corrections[0]
    created_correction_add = multi_corrections[1]

    assert (
        created_correction.object_detection_id
        == detection_correction_data["create"]["object_detection_id"]
    )
    assert created_correction_add.object_detection_id is None
    assert created_correction_add.action == "add"
    assert created_correction_add.new_detection_id == 1


def test_add_detection_correction_with_errors(
    get_session, created_object_detection, detection_correction_data
):
    # create first valid item
    _ = created_object_detection()

    # object_detection_id is None and action is not "add"
    sample_data = detection_correction_data["create"].copy()
    sample_data["object_detection_id"] = None
    sample_data["action"] = "update"
    with pytest.raises(ValueError):
        detection_correction_crud.add(get_session, **sample_data)

    # object_detection_id is not None and action is "add"
    sample_data = detection_correction_data["create"].copy()
    sample_data["action"] = "add"
    with pytest.raises(ValueError):
        detection_correction_crud.add(get_session, **sample_data)


def test_update_detection_correction_update_fields(
    get_session, created_detection_correction, detection_correction_data
):
    created_correction = created_detection_correction()

    last_updated_before = created_correction.last_updated

    updated_correction = detection_correction_crud.update(
        get_session, created_correction.id, **detection_correction_data["update"]
    )

    last_updated_after = updated_correction.last_updated

    assert updated_correction is not None
    assert updated_correction.id == created_correction.id
    for field, value in detection_correction_data["update"].items():
        actual_value = getattr(updated_correction, field)
        assert actual_value == value
    assert last_updated_after > last_updated_before


def test_update_missing_detection_correction_returns_none(
    get_session, detection_correction_data
):
    assert (
        detection_correction_crud.update(
            get_session, 999_999, **detection_correction_data["update"]
        )
        is None
    )


def test_update_detection_correction_without_changes_keeps_row(
    get_session, created_detection_correction
):
    created_correction = created_detection_correction()
    last_updated_before = created_correction.last_updated

    updated_correction = detection_correction_crud.update(
        get_session, created_correction.id
    )

    assert updated_correction is created_correction
    assert updated_correction.last_updated == last_updated_before
    assert updated_correction.daily_analysis_warning is None


def test_top_classification_returns_none_without_classifications(
    created_object_detection,
):
    assert detection_crud.top_classification(created_object_detection()) is None


def test_top_classification_returns_most_confident(
    get_session,
    created_species_classification,
    species_classification_data,
    taxonomy_data,
):
    most_confident = created_species_classification()  # confidence 0.92
    other_taxonomy = taxonomy_crud.add(get_session, **taxonomy_data["create_another"])
    classification_crud.add(
        get_session,
        **{
            **species_classification_data["create_another"],
            "taxonomy_id": other_taxonomy.id,
        },
    )  # confidence 0.85
    detection = detection_crud.get(get_session, most_confident.object_detection_id)
    get_session.refresh(detection)

    assert detection_crud.top_classification(detection) == most_confident


# tests for the corrections a user makes on a detection, each one transaction with
# the daily analysis


def test_a_model_detection_is_corrected_once_per_user(
    get_session, setup, analyzed_detection
):
    first = detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
        corrected_bbox=NEW_BBOX,
    )
    second = detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
        corrected_class="rodent",
    )

    assert second.id == first.id
    assert count_rows(get_session, DetectionCorrection) == 1
    # the ids come from the detection, the box is kept when only the class changes
    assert (second.image_capture_id, second.det_model_id) == (
        analyzed_detection.image_capture_id,
        analyzed_detection.det_model_id,
    )
    assert (second.corrected_bbox, second.corrected_class) == (NEW_BBOX, "rodent")
    assert second.action == "update"
    assert second.daily_analysis_warning is None


def test_a_new_correction_keeps_what_was_not_given(
    get_session, setup, analyzed_detection
):
    correction = detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
    )

    assert (correction.corrected_bbox, correction.corrected_class) == (
        BBOX,
        "animal",
    )


def test_a_detection_correction_keeps_its_comment_until_a_new_one_is_given(
    get_session, setup, analyzed_detection
):
    comments = []
    for changes in ({"comment": "first"}, {}, {"comment": "second"}):
        correction = detection_correction_crud.correct_existing_detection(
            get_session,
            app_user_id=setup.user1.id,
            object_detection_id=analyzed_detection.id,
            **changes,
        )
        comments.append(correction.comment)

    assert comments == ["first", "first", "second"]


def test_users_correct_a_model_detection_separately(
    get_session, setup, analyzed_detection
):
    for user in (setup.user1, setup.user2):
        detection_correction_crud.correct_existing_detection(
            get_session, app_user_id=user.id, object_detection_id=analyzed_detection.id
        )

    assert count_rows(get_session, DetectionCorrection) == 2


def test_a_removed_model_detection_is_not_counted(
    get_session, setup, analyzed_detection
):
    assert species_counts(get_session, setup) == {setup.rat.id: 1}

    removed = detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
        action="remove",
    )

    assert removed.action == "remove"
    assert removed.corrected_bbox == BBOX
    assert species_counts(get_session, setup) == {}


def test_an_update_brings_a_removed_detection_back(
    get_session, setup, analyzed_detection
):
    for action in ("remove", "update"):
        restored = detection_correction_crud.correct_existing_detection(
            get_session,
            app_user_id=setup.user1.id,
            object_detection_id=analyzed_detection.id,
            action=action,
        )

    assert restored.action == "update"
    assert species_counts(get_session, setup) == {setup.rat.id: 1}


def test_an_added_detection_comes_with_its_species(
    get_session, setup, analyzed_detection, add_user_mouse
):
    added = add_user_mouse()

    assert added.action == "add"
    assert added.object_detection_id is None
    assert added.new_detection_id is not None
    (species,) = added.classification_corrections
    assert (species.action, species.new_obj_det_id) == ("add", added.new_detection_id)
    assert species.new_classification_id is not None
    assert species.corrected_taxonomy_id == setup.mouse.id
    assert species_counts(get_session, setup) == {setup.rat.id: 1, setup.mouse.id: 1}


def test_an_added_detection_is_one_transaction(
    get_session, setup, analyzed_image, add_user_mouse
):
    unknown_taxonomy_id = setup.mouse.id + 100

    with pytest.raises(IntegrityError, match="taxonomy"):
        add_user_mouse(corrected_taxonomy_id=unknown_taxonomy_id)

    assert count_rows(get_session, DetectionCorrection) == 0
    assert count_rows(get_session, ClassificationCorrection) == 0


@pytest.mark.parametrize(
    "change_species", [False, True], ids=["box-only", "box-and-species"]
)
def test_an_added_detection_is_edited_in_place_by_the_latest_editor(
    get_session, setup, add_user_mouse, change_species
):
    added = add_user_mouse()

    edited = detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user2.id,
        new_detection_id=added.new_detection_id,
        corrected_bbox=BBOX,
        corrected_taxonomy_id=setup.rat.id if change_species else None,
    )

    assert edited.id == added.id
    assert count_rows(get_session, DetectionCorrection) == 1
    assert (edited.app_user_id, edited.corrected_bbox) == (setup.user2.id, BBOX)
    assert edited.action == "add"
    (species,) = edited.classification_corrections
    expected_user = setup.user2 if change_species else setup.user1
    expected_taxonomy = setup.rat if change_species else setup.mouse
    assert (species.app_user_id, species.corrected_taxonomy_id) == (
        expected_user.id,
        expected_taxonomy.id,
    )


def test_a_removed_added_detection_is_deleted_with_its_species(
    get_session, setup, analyzed_detection, add_user_mouse
):
    added = add_user_mouse()

    result = detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user1.id,
        new_detection_id=added.new_detection_id,
        action="remove",
    )

    assert result == CorrectionDeleteResult(deleted=True)
    assert count_rows(get_session, DetectionCorrection) == 0
    assert count_rows(get_session, ClassificationCorrection) == 0
    assert species_counts(get_session, setup) == {setup.rat.id: 1}


def test_a_detection_correction_keeps_the_species_correction(
    get_session, setup, analyzed_detection
):
    classification_correction_crud.correct_existing_classification(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
        corrected_taxonomy_id=setup.mouse.id,
    )
    detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
        corrected_bbox=NEW_BBOX,
    )

    assert species_counts(get_session, setup) == {setup.mouse.id: 1}


def test_a_box_and_species_can_be_corrected_together(
    get_session, setup, analyzed_detection
):
    edited = detection_correction_crud.correct_existing_detection(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
        corrected_bbox=NEW_BBOX,
        corrected_taxonomy_id=setup.mouse.id,
    )
    assert edited.corrected_bbox == NEW_BBOX
    assert count_rows(get_session, ClassificationCorrection) == 1
    assert species_counts(get_session, setup) == {setup.mouse.id: 1}


def test_an_invalid_species_rolls_back_the_box_edit(
    get_session, setup, analyzed_detection
):
    with pytest.raises(IntegrityError, match="taxonomy"):
        detection_correction_crud.correct_existing_detection(
            get_session,
            app_user_id=setup.user1.id,
            object_detection_id=analyzed_detection.id,
            corrected_bbox=NEW_BBOX,
            corrected_taxonomy_id=setup.mouse.id + 100,
        )
    assert count_rows(get_session, DetectionCorrection) == 0
    assert count_rows(get_session, ClassificationCorrection) == 0
    assert species_counts(get_session, setup) == {setup.rat.id: 1}


@pytest.mark.parametrize(
    "targets",
    [{}, {"object_detection_id": 1, "new_detection_id": 1}],
    ids=["none", "both"],
)
def test_a_detection_correction_needs_one_target(get_session, setup, targets):
    with pytest.raises(ValueError, match="exactly one"):
        detection_correction_crud.correct_existing_detection(
            get_session, app_user_id=setup.user1.id, **targets
        )


@pytest.mark.parametrize(
    "target", ["object_detection_id", "new_detection_id"], ids=["model", "added"]
)
def test_a_missing_detection_is_refused(get_session, setup, target):
    with pytest.raises(ValueError, match="does not exist"):
        detection_correction_crud.correct_existing_detection(
            get_session, app_user_id=setup.user1.id, **{target: 999}
        )


def test_action_add_is_refused_for_an_existing_detection(
    get_session, setup, analyzed_detection
):
    with pytest.raises(ValueError, match="'update' or 'remove'"):
        detection_correction_crud.correct_existing_detection(
            get_session,
            app_user_id=setup.user1.id,
            object_detection_id=analyzed_detection.id,
            action="add",
        )
