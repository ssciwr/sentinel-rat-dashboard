import pytest
from sqlalchemy.exc import IntegrityError

from dashboard.db import (
    classification_correction_crud,
    classification_crud,
    detection_crud,
    taxonomy_crud,
)
from dashboard.db.data_model import ClassificationCorrection

from .analysis_result.helpers import (
    add_detection,
    add_detection_correction,
    compute,
    count_rows,
    species_counts,
)


# test for SpeciesClassificationCRUD
def test_add_species_classification_creates_row(
    created_species_classification,
    species_classification_data,
):
    created_classification = created_species_classification()

    assert created_classification.id is not None
    assert (
        created_classification.object_detection_id
        == species_classification_data["create"]["object_detection_id"]
    )
    assert (
        created_classification.taxonomy_id
        == species_classification_data["create"]["taxonomy_id"]
    )
    assert (
        created_classification.clas_model_id
        == species_classification_data["create"]["clas_model_id"]
    )
    assert (
        created_classification.confidence
        == species_classification_data["create"]["confidence"]
    )


def test_refuse_update(created_species_classification, species_classification_data):
    created_classification = created_species_classification()

    with pytest.raises(NotImplementedError):
        classification_crud.update(
            session=None,
            id=created_classification.id,
            **species_classification_data["update"],
        )


# test for ClassificationCorrectionCRUD
def test_add_classification_correction_creates_row(
    created_classification_correction,
    classification_correction_data,
):
    created_correction = created_classification_correction()

    assert created_correction.id is not None
    for field, expected_value in classification_correction_data["create"].items():
        actual_value = getattr(created_correction, field)
        assert actual_value == expected_value
    assert created_correction.new_classification_id is None


def test_add_classification_correction_with_add_action(
    created_multi_classification_corrections,
    classification_correction_data,
):
    multi_corrections = created_multi_classification_corrections()
    created_correction = multi_corrections[0]
    created_correction_add = multi_corrections[1]

    assert (
        created_correction.species_classification_id
        == classification_correction_data["create"]["species_classification_id"]
    )
    assert created_correction_add.species_classification_id is None
    assert created_correction_add.action == "add"
    assert created_correction_add.new_classification_id == 1


def test_add_classification_correction_with_errors(
    get_session,
    created_classification_correction,
    classification_correction_data,
):
    # create a valid correction first
    _ = created_classification_correction()

    # None species_classification_id
    # add action
    # None new_obj_det_id
    sample_data = classification_correction_data["create"].copy()
    sample_data["species_classification_id"] = None
    sample_data["action"] = "add"
    sample_data["new_obj_det_id"] = None
    with pytest.raises(ValueError):
        classification_correction_crud.add(get_session, **sample_data)

    # None species_classification_id
    # not add action
    sample_data = classification_correction_data["create"].copy()
    sample_data["species_classification_id"] = None
    with pytest.raises(ValueError):
        classification_correction_crud.add(get_session, **sample_data)

    # not None species_classification_id
    # add action
    sample_data = classification_correction_data["create"].copy()
    sample_data["species_classification_id"] = 1
    sample_data["action"] = "add"
    with pytest.raises(ValueError):
        classification_correction_crud.add(get_session, **sample_data)


def test_add_classification_correction_with_warning(
    get_session,
    classification_correction_data,
    created_multi_detection_corrections,
    created_species_classification,
):
    # not None species_classification_id
    # not add action
    # not None new_obj_det_id
    sample_data = classification_correction_data["create"].copy()
    sample_data["new_obj_det_id"] = 1
    created_multi_detection_corrections()
    created_species_classification()
    with pytest.warns(UserWarning):
        add_item = classification_correction_crud.add(get_session, **sample_data)

    assert add_item.new_classification_id is None
    assert add_item.new_obj_det_id is None


def test_update_classification_correction_update_fields(
    get_session,
    created_classification_correction,
    classification_correction_data,
):
    created_correction = created_classification_correction()

    last_updated_before = created_correction.last_updated

    updated_correction = classification_correction_crud.update(
        get_session, created_correction.id, **classification_correction_data["update"]
    )

    last_updated_after = updated_correction.last_updated

    assert updated_correction is not None
    assert updated_correction.id == created_correction.id
    for field, expected_value in classification_correction_data["update"].items():
        actual_value = getattr(updated_correction, field)
        assert actual_value == expected_value

    assert last_updated_after > last_updated_before


def test_update_classification_correction_changes_taxonomy(
    get_session,
    created_classification_correction,
    taxonomy_data,
):
    created_correction = created_classification_correction()
    other_taxonomy = taxonomy_crud.add(get_session, **taxonomy_data["create_another"])

    updated_correction = classification_correction_crud.update(
        get_session, created_correction.id, corrected_taxonomy_id=other_taxonomy.id
    )

    assert updated_correction.corrected_taxonomy_id == other_taxonomy.id


@pytest.mark.parametrize(
    "field",
    [
        "species_classification_id",
        "app_user_id",
        "new_obj_det_id",
        "new_classification_id",
    ],
)
def test_update_classification_correction_refuses_other_foreign_keys(
    get_session, created_classification_correction, field
):
    created_correction = created_classification_correction()

    with pytest.raises(ValueError, match="Unsupported"):
        classification_correction_crud.update(
            get_session, created_correction.id, **{field: 2}
        )


def test_update_missing_classification_correction_returns_none(
    get_session, classification_correction_data
):
    assert (
        classification_correction_crud.update(
            get_session, 999_999, **classification_correction_data["update"]
        )
        is None
    )


# the foreign keys keep a stored correction from referencing a missing item,
# so the image lookup is checked with a correction that is not stored
@pytest.mark.parametrize(
    "reference",
    [
        {"species_classification_id": 999_999},
        {"object_detection_id": 999_999},
        {"species_classification_id": None, "new_obj_det_id": 999_999},
    ],
    ids=["missing_classification", "missing_detection", "missing_added_detection"],
)
def test_image_of_correction_with_missing_reference_is_none(get_session, reference):
    correction = ClassificationCorrection(**reference)

    assert (
        classification_correction_crud._image_capture_id(get_session, correction)
        is None
    )


# tests for the species corrections a user makes on a detection, each one
# transaction with the daily analysis


def test_a_model_detection_gets_another_species(get_session, setup, analyzed_detection):
    for taxonomy in (setup.rat, setup.mouse):
        correction = classification_correction_crud.correct_existing_classification(
            get_session,
            app_user_id=setup.user1.id,
            object_detection_id=analyzed_detection.id,
            corrected_taxonomy_id=taxonomy.id,
        )

    assert count_rows(get_session, ClassificationCorrection) == 1
    assert correction.object_detection_id == analyzed_detection.id
    assert correction.species_classification_id is None
    assert correction.new_classification_id is None
    assert correction.action == "update"
    assert species_counts(get_session, setup) == {setup.mouse.id: 1}


def test_a_detection_without_classification_gets_a_species(
    get_session, setup, analyzed_image
):
    unclassified = add_detection(get_session, setup, analyzed_image)
    compute(get_session)
    assert species_counts(get_session, setup) == {}

    classification_correction_crud.correct_existing_classification(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=unclassified.id,
        corrected_taxonomy_id=setup.rat.id,
    )

    assert species_counts(get_session, setup) == {setup.rat.id: 1}


def test_an_added_detection_has_one_species_row_of_the_latest_editor(
    get_session, setup, analyzed_detection, add_user_mouse
):
    added = add_user_mouse()

    correction = classification_correction_crud.correct_existing_classification(
        get_session,
        app_user_id=setup.user2.id,
        new_obj_det_id=added.new_detection_id,
        corrected_taxonomy_id=setup.rat.id,
    )

    assert count_rows(get_session, ClassificationCorrection) == 1
    assert (correction.app_user_id, correction.action) == (setup.user2.id, "add")
    # the model's rat and the added detection, now a rat too
    assert species_counts(get_session, setup) == {setup.rat.id: 2}


def test_an_added_detection_without_species_gets_one(
    get_session, setup, analyzed_image, analyzed_detection
):
    added = add_detection_correction(get_session, setup, analyzed_image)
    assert count_rows(get_session, ClassificationCorrection) == 0

    correction = classification_correction_crud.correct_existing_classification(
        get_session,
        app_user_id=setup.user2.id,
        new_obj_det_id=added.new_detection_id,
        corrected_taxonomy_id=setup.mouse.id,
    )

    assert count_rows(get_session, ClassificationCorrection) == 1
    assert correction.new_obj_det_id == added.new_detection_id
    assert correction.new_classification_id is not None
    assert (correction.app_user_id, correction.action) == (setup.user2.id, "add")
    # the model's rat and the added detection, now a mouse
    assert species_counts(get_session, setup) == {setup.rat.id: 1, setup.mouse.id: 1}


def test_an_earlier_reviewer_can_relabel_a_legacy_box(
    get_session, setup, analyzed_detection, add_user_mouse
):
    added = add_user_mouse()
    (initial,) = added.classification_corrections
    legacy = classification_correction_crud.add(
        get_session,
        species_classification_id=None,
        new_obj_det_id=added.new_detection_id,
        app_user_id=setup.user2.id,
        corrected_taxonomy_id=setup.rat.id,
        action="add",
    )
    saved = classification_correction_crud.correct_existing_classification(
        get_session,
        new_obj_det_id=added.new_detection_id,
        app_user_id=setup.user1.id,
        corrected_taxonomy_id=setup.mouse.id,
    )
    assert saved.id == initial.id
    assert legacy.app_user_id == setup.user2.id
    assert species_counts(get_session, setup) == {setup.rat.id: 1, setup.mouse.id: 1}


def test_a_species_correction_keeps_its_comment_until_a_new_one_is_given(
    get_session, setup, analyzed_detection
):
    comments = []
    for changes in ({"comment": "first"}, {}, {"comment": "second"}):
        correction = classification_correction_crud.correct_existing_classification(
            get_session,
            app_user_id=setup.user1.id,
            object_detection_id=analyzed_detection.id,
            corrected_taxonomy_id=setup.mouse.id,
            **changes,
        )
        comments.append(correction.comment)

    assert comments == ["first", "first", "second"]


@pytest.mark.parametrize(
    "targets",
    [{}, {"object_detection_id": 1, "new_obj_det_id": 1}],
    ids=["none", "both"],
)
def test_a_species_correction_needs_one_target(get_session, setup, targets):
    with pytest.raises(ValueError, match="exactly one"):
        classification_correction_crud.correct_existing_classification(
            get_session,
            app_user_id=setup.user1.id,
            corrected_taxonomy_id=setup.rat.id,
            **targets,
        )


@pytest.mark.parametrize(
    "target", ["object_detection_id", "new_obj_det_id"], ids=["model", "added"]
)
def test_a_species_of_a_missing_detection_is_refused(get_session, setup, target):
    with pytest.raises(ValueError, match="does not exist"):
        classification_correction_crud.correct_existing_classification(
            get_session,
            app_user_id=setup.user1.id,
            corrected_taxonomy_id=setup.rat.id,
            **{target: 999},
        )


def test_the_database_refuses_a_species_correction_with_two_targets(
    get_session, setup, analyzed_detection
):
    data = {
        "species_classification_id": analyzed_detection.species_classifications[0].id,
        "object_detection_id": analyzed_detection.id,
        "new_obj_det_id": None,
        "new_classification_id": None,
        "app_user_id": setup.user1.id,
        "corrected_taxonomy_id": setup.mouse.id,
        "action": "update",
    }
    get_session.add(ClassificationCorrection(**data))

    with pytest.raises(IntegrityError, match="ck_classification_correction_one_target"):
        get_session.commit()
    get_session.rollback()


def test_add_function_refuses_a_species_correction_with_two_targets(
    get_session, setup, analyzed_detection
):
    data = {
        "species_classification_id": analyzed_detection.species_classifications[0].id,
        "object_detection_id": analyzed_detection.id,
        "new_obj_det_id": None,
        "app_user_id": setup.user1.id,
        "corrected_taxonomy_id": setup.mouse.id,
    }

    with pytest.raises(ValueError, match="can't be given together"):
        classification_correction_crud.add(get_session, **data)


def test_add_function_stores_a_species_correction_of_a_model_detection(
    get_session, setup, analyzed_detection
):
    correction = classification_correction_crud.add(
        get_session,
        species_classification_id=None,
        object_detection_id=analyzed_detection.id,
        new_obj_det_id=None,
        app_user_id=setup.user1.id,
        corrected_taxonomy_id=setup.mouse.id,
    )

    assert correction.object_detection_id == analyzed_detection.id
    assert correction.new_classification_id is None
    assert correction.action == "update"
    # the daily analysis of the detection's image is updated
    assert species_counts(get_session, setup) == {setup.mouse.id: 1}


def test_add_function_refuses_to_add_a_species_to_a_model_detection(
    get_session, setup, analyzed_detection
):
    with pytest.raises(ValueError, match="action must be 'update'"):
        classification_correction_crud.add(
            get_session,
            species_classification_id=None,
            object_detection_id=analyzed_detection.id,
            new_obj_det_id=None,
            app_user_id=setup.user1.id,
            corrected_taxonomy_id=setup.mouse.id,
            action="add",
        )


def test_deleting_a_detection_deletes_its_species_corrections(
    get_session, setup, analyzed_detection
):
    classification_correction_crud.correct_existing_classification(
        get_session,
        app_user_id=setup.user1.id,
        object_detection_id=analyzed_detection.id,
        corrected_taxonomy_id=setup.mouse.id,
    )

    detection_crud.delete(get_session, analyzed_detection.id)

    assert count_rows(get_session, ClassificationCorrection) == 0
