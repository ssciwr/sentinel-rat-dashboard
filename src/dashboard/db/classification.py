"""CRUD helpers for the species_classification table"""

import warnings
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Sequence, func, select
from sqlalchemy.orm import Session

from dashboard.db.crud import CRUDBase

from . import utils
from .analysis_result import (
    CorrectionDeleteResult,
    _latest,
    daily_analysis_result_crud,
)
from .data_model import (
    ClassificationCorrection,
    DetectionCorrection,
    ObjectDetection,
    SpeciesClassification,
)


def _next_new_classification_id(session: Session) -> int:
    """Return the next id of a classification of a detection added by a user."""

    return session.scalar(select(Sequence("new_classification_id_seq").next_value()))


class SpeciesClassificationCRUD(CRUDBase[SpeciesClassification]):
    """CRUD helper for the species_classification table."""

    def __init__(self):
        super().__init__(SpeciesClassification)

    def add(
        self,
        session: Session,
        *,
        object_detection_id: int,
        taxonomy_id: int,
        clas_model_id: int,
        confidence: float,
        created_at: datetime | None = None,
    ) -> SpeciesClassification:
        """Insert a new species_classification row and return the persisted object."""

        species_classification = SpeciesClassification(
            object_detection_id=object_detection_id,
            taxonomy_id=taxonomy_id,
            clas_model_id=clas_model_id,
            confidence=confidence,
        )

        if created_at is not None:
            species_classification.created_at = created_at

        session.add(species_classification)
        utils.commit(session)
        session.refresh(species_classification)

        return species_classification

    def update(self, *args, **kwargs) -> None:
        """This method is not intended to be used directly.
        Correction of a classification should be stored in ClassificationCorrection table.
        """
        raise NotImplementedError(
            "Direct update of species_classification is not allowed. "
            "Use ClassificationCorrectionCRUD to store corrections for species classifications."
        )


class ClassificationCorrectionCRUD(CRUDBase[ClassificationCorrection]):
    """CRUD helper for the classification_correction table."""

    def __init__(self):
        super().__init__(ClassificationCorrection)

    def add(
        self,
        session: Session,
        *,
        species_classification_id: int | None,
        new_obj_det_id: int | None,
        app_user_id: int,
        corrected_taxonomy_id: int,
        comment: str | None = None,
        last_updated: datetime | None = None,
        action: Literal["add", "update"] = "update",
        object_detection_id: int | None = None,
    ) -> ClassificationCorrection:
        """Insert a new classification_correction row and return the persisted object.
        Its daily_analysis_warning tells if the daily analysis couldn't be updated.

        A correction is of exactly one of: a model classification
        (species_classification_id), a model detection (object_detection_id, e.g. one
        without classification) or a detection added by a user (new_obj_det_id).

        Low level, for tests and scripts: it doesn't check the row against the
        detection or the user's other corrections. The app should use
        correct_existing_classification, or add a detection with its species by
        detection_correction_crud.add_user_defined_detection, instead."""

        classification_correction = ClassificationCorrection(
            species_classification_id=species_classification_id,
            object_detection_id=object_detection_id,
            new_obj_det_id=new_obj_det_id,
            app_user_id=app_user_id,
            corrected_taxonomy_id=corrected_taxonomy_id,
            comment=comment,
            action=action,
        )

        # in case of a new detection correction is added into DetectionCorrection table
        # a new_classification_id will be generated as the next sequence value across rows
        # this only happens when action is "add", species_classification_id is None,
        # and new_obj_det_id is fetched from the newly added detection correction,
        # which is done in the application layer.
        if object_detection_id is not None:
            if species_classification_id is not None or new_obj_det_id is not None:
                raise ValueError(
                    "object_detection_id can't be given together with "
                    "species_classification_id or new_obj_det_id."
                )
            if action == "add":
                raise ValueError(
                    "action must be 'update' for a correction of a model detection."
                )
            classification_correction.new_classification_id = None
        elif species_classification_id is None and action == "add":
            if new_obj_det_id is None:
                raise ValueError(
                    "new_obj_det_id must be provided when adding a new classification correction "
                    "for a newly added detection correction, "
                )

            classification_correction.new_classification_id = (
                _next_new_classification_id(session)
            )
        elif species_classification_id is not None and action != "add":
            # no new classification is added
            if new_obj_det_id is not None:
                warnings.warn(
                    "new_obj_det_id is provided but species_classification_id is not None "
                    "and action is not 'add', "
                    "which is used when the new classification correction does not "
                    "correspond to a newly added detection correction. "
                    "Therefore, new_obj_det_id will be ignored."
                )
            classification_correction.new_obj_det_id = None
            classification_correction.new_classification_id = None
        elif species_classification_id is None and action != "add":
            raise ValueError(
                "species_classification_id must be provided unless action is 'add'."
            )
        else:
            raise ValueError(
                "species_classification_id must be None when action is 'add'."
            )

        if last_updated is not None:
            classification_correction.last_updated = last_updated

        session.add(classification_correction)
        # a correction of an already aggregated image changes its daily results
        classification_correction.daily_analysis_warning = (
            daily_analysis_result_crud.commit_with_recompute(
                session, self._image_capture_id(session, classification_correction)
            )
        )
        session.refresh(classification_correction)

        return classification_correction

    def update(
        self,
        session: Session,
        classification_correction_id: int,
        **changes: Any,
    ) -> ClassificationCorrection | None:
        """Update a classification_correction row and return the refreshed object, or None if missing.
        Its daily_analysis_warning tells if the daily analysis couldn't be updated.

        Low level, for tests and scripts: it doesn't check the row against the
        detection or the user's other corrections. The app should use
        correct_existing_classification, or add a detection with its species by
        detection_correction_crud.add_user_defined_detection, instead."""

        classification_correction = session.get(
            self.model, classification_correction_id
        )
        if classification_correction is None:
            return None

        # reset daily_analysis_warning to None before updating,
        # as the update may change the daily results
        classification_correction.daily_analysis_warning = None

        non_pk_fk_fields = {
            col.name
            for col in ClassificationCorrection.__table__.columns
            if not col.primary_key and not col.foreign_keys
        }

        # the corrected species can change, the corrected item and the user can't
        allowed_fields = non_pk_fk_fields - {
            "new_obj_det_id",
            "new_classification_id",
            "last_updated",
        } | {"corrected_taxonomy_id"}

        unsupported_fields = set(changes.keys()) - allowed_fields
        if unsupported_fields:
            raise ValueError(
                f"Unsupported classification_correction fields: {sorted(unsupported_fields)}"
            )

        # raise error if action is updated to "add"
        if "action" in changes and changes["action"] == "add":
            raise ValueError(
                "Direct update of action to 'add' is not allowed. "
                "Use the add() method to create a new classification correction."
            )

        if not changes:
            return classification_correction

        # update last_updated to current timestamp
        classification_correction.last_updated = func.now()

        super().update(
            session,
            classification_correction_id,
            allowed_fields=allowed_fields,
            commit=False,
            **changes,
        )
        classification_correction.daily_analysis_warning = (
            daily_analysis_result_crud.commit_with_recompute(
                session, self._image_capture_id(session, classification_correction)
            )
        )
        session.refresh(classification_correction)
        return classification_correction

    def delete(self, session: Session, id: int) -> CorrectionDeleteResult:
        """Delete a classification_correction row and rebuild the daily results of
        its image if they used it. The result is true if deleted, and its
        daily_analysis_warning tells if the daily analysis couldn't be updated."""

        classification_correction = session.get(ClassificationCorrection, id)
        if classification_correction is None:
            return CorrectionDeleteResult(deleted=False)

        image_capture_id = self._image_capture_id(session, classification_correction)
        session.delete(classification_correction)
        return CorrectionDeleteResult(
            deleted=True,
            daily_analysis_warning=daily_analysis_result_crud.commit_with_recompute(
                session, image_capture_id
            ),
        )

    def _image_capture_id(
        self, session: Session, classification_correction: ClassificationCorrection
    ) -> int | None:
        """Return the id of the image a classification correction belongs to,
        or None if its classification or added detection doesn't exist."""

        if classification_correction.species_classification_id is not None:
            classification = session.get(
                SpeciesClassification,
                classification_correction.species_classification_id,
            )
            if classification is None:
                return None
            return classification.object_detection.image_capture_id

        if classification_correction.object_detection_id is not None:
            detection = session.get(
                ObjectDetection, classification_correction.object_detection_id
            )
            return None if detection is None else detection.image_capture_id

        detection_correction = session.scalars(
            select(DetectionCorrection).where(
                DetectionCorrection.new_detection_id
                == classification_correction.new_obj_det_id
            )
        ).first()
        if detection_correction is None:
            return None
        return detection_correction.image_capture_id

    def correct_existing_classification(
        self,
        session: Session,
        *,
        app_user_id: int,
        corrected_taxonomy_id: int,
        object_detection_id: int | None = None,
        new_obj_det_id: int | None = None,
        comment: str | None = None,
    ) -> ClassificationCorrection:
        """Set the species of a detection, in one transaction with the daily analysis.
        Give exactly one of object_detection_id, for a detection of a model (A), or
        new_obj_det_id, the new_detection_id of a detection added by a user (B).

        (A) A model detection: the user's species correction of it is created, or
        updated if the user already made one, with action "update". It points at the
        detection itself (object_detection_id), not at one of its classifications, so
        that a detection without classification can get a species too. If the
        detection also has species corrections stored on its classifications, the
        daily analysis uses the one made last, wherever it is stored.

        (B) An added detection: its species row is updated and belongs to app_user_id,
        the latest editor. If legacy edits left several rows, reuse the editor's row
        when present. Its action stays "add". Create a row if there is none yet.

        Raises ValueError if the detection doesn't exist. The daily_analysis_warning
        of the result tells if the daily analysis couldn't be updated."""

        if (object_detection_id is None) == (new_obj_det_id is None):
            raise ValueError(
                "Give exactly one of object_detection_id and new_obj_det_id."
            )

        target: ObjectDetection | DetectionCorrection | None
        if object_detection_id is not None:
            # the lock keeps edits of the same detection from racing each other
            target = session.get(
                ObjectDetection, object_detection_id, with_for_update=True
            )
            if target is None:
                raise ValueError(f"Detection {object_detection_id} does not exist.")
        else:
            target = session.scalar(
                select(DetectionCorrection)
                .filter_by(new_detection_id=new_obj_det_id)
                .with_for_update()
            )
            if target is None:
                raise ValueError(f"Added detection {new_obj_det_id} does not exist.")

        correction = self._stage_classification_correction(
            session,
            detection=target,
            app_user_id=app_user_id,
            corrected_taxonomy_id=corrected_taxonomy_id,
            comment=comment,
        )
        correction.daily_analysis_warning = (
            daily_analysis_result_crud.commit_with_recompute(
                session, target.image_capture_id
            )
        )
        session.refresh(correction)
        return correction

    def _stage_classification_correction(
        self,
        session: Session,
        *,
        detection: ObjectDetection | DetectionCorrection,
        app_user_id: int,
        corrected_taxonomy_id: int,
        comment: str | None = None,
    ) -> ClassificationCorrection:
        """Set the species of a locked detection without committing."""
        if isinstance(detection, ObjectDetection):
            correction = session.scalar(
                select(ClassificationCorrection).filter_by(
                    object_detection_id=detection.id, app_user_id=app_user_id
                )
            )
            if correction is None:
                correction = ClassificationCorrection(
                    object_detection_id=detection.id,
                    new_classification_id=None,
                    app_user_id=app_user_id,
                    action="update",
                )
                session.add(correction)
        else:
            corrections = detection.classification_corrections
            correction = next(
                (saved for saved in corrections if saved.app_user_id == app_user_id),
                None,
            )
            if correction is None:
                correction = _latest(corrections)
            if correction is None:
                correction = self._add_user_defined_classification(
                    session,
                    detection_correction=detection,
                    app_user_id=app_user_id,
                    corrected_taxonomy_id=corrected_taxonomy_id,
                )
            correction.app_user_id = app_user_id

        correction.corrected_taxonomy_id = corrected_taxonomy_id
        if comment is not None:
            correction.comment = comment
        # Record the edit after acquiring the detection lock.
        correction.last_updated = func.clock_timestamp()
        return correction

    def _add_user_defined_classification(
        self,
        session: Session,
        *,
        detection_correction: DetectionCorrection,
        app_user_id: int,
        corrected_taxonomy_id: int,
        comment: str | None = None,
    ) -> ClassificationCorrection:
        """Add the species of a detection added by a user, with action "add", to the
        session without committing. Only called together with adding the detection
        (see DetectionCorrectionCRUD.add_user_defined_detection) or, for an added
        detection still without species, by correct_existing_classification."""

        correction = ClassificationCorrection(
            species_classification_id=None,
            object_detection_id=None,
            new_obj_det_id=detection_correction.new_detection_id,
            new_classification_id=_next_new_classification_id(session),
            app_user_id=app_user_id,
            corrected_taxonomy_id=corrected_taxonomy_id,
            comment=comment,
            action="add",
        )
        # through the relationship, so the detection is inserted first
        correction.detection_correction = detection_correction
        session.add(correction)
        return correction


# Create instances of the CRUD classes for use in other parts of the application
classification_crud = SpeciesClassificationCRUD()
classification_correction_crud = ClassificationCorrectionCRUD()
