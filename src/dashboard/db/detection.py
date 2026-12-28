"""CRUD helpers for the object_detection table"""

from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Sequence, func, select
from sqlalchemy.orm import Session

from dashboard.db.crud import CRUDBase

from . import utils
from .analysis_result import CorrectionDeleteResult, daily_analysis_result_crud
from .classification import classification_correction_crud
from .data_model import DetectionCorrection, ObjectDetection, SpeciesClassification


class ObjectDetectionCRUD(CRUDBase[ObjectDetection]):
    def __init__(self):
        """CRUD helper for the object_detection table."""
        super().__init__(ObjectDetection)

    def add(
        self,
        session: Session,
        *,
        image_capture_id: int,
        det_model_id: int,
        confidence: float,
        bbox: Any,
        detected_class: str,
        created_at: datetime | None = None,
    ) -> ObjectDetection:
        """Insert a new object_detection row and return the persisted object."""

        object_detection = ObjectDetection(
            image_capture_id=image_capture_id,
            det_model_id=det_model_id,
            confidence=confidence,
            bbox=bbox,
            detected_class=detected_class,
        )

        if created_at is not None:
            object_detection.created_at = created_at

        session.add(object_detection)
        utils.commit(session)
        session.refresh(object_detection)

        return object_detection

    def top_classification(
        self, detection: ObjectDetection
    ) -> SpeciesClassification | None:
        """Return the most confident species classification of a detection,
        or None if it was not classified (e.g. not an animal)."""

        return max(
            detection.species_classifications,
            key=lambda classification: classification.confidence,
            default=None,
        )

    def update(self, *args, **kwargs) -> Any:
        """This method is not intended to be used directly.
        Correction of a detection should be stored in DetectionCorrection table."""

        raise NotImplementedError(
            "Direct update of object_detection is not allowed. "
            "Use DetectionCorrectionCRUD to store corrections for object detections."
        )


class DetectionCorrectionCRUD(CRUDBase[DetectionCorrection]):
    """CRUD helper for the detection_correction table."""

    def __init__(self):
        super().__init__(DetectionCorrection)

    def add(
        self,
        session: Session,
        *,
        object_detection_id: int | None,
        image_capture_id: int,
        det_model_id: int,
        app_user_id: int,
        corrected_bbox: Any,
        corrected_class: str,
        comment: str | None = None,
        last_updated: datetime | None = None,
        action: Literal["add", "update", "remove"] = "update",
    ) -> DetectionCorrection:
        """Insert a new detection_correction row and return the persisted object.
        Its daily_analysis_warning tells if the daily analysis couldn't be updated.

        Low level, for tests and scripts: it doesn't check the row against the
        detection or the user's other corrections. The app should use
        correct_existing_detection or add_user_defined_detection instead."""

        detection_correction = DetectionCorrection(
            object_detection_id=object_detection_id,
            image_capture_id=image_capture_id,
            det_model_id=det_model_id,
            app_user_id=app_user_id,
            corrected_bbox=corrected_bbox,
            corrected_class=corrected_class,
            comment=comment,
            action=action,
        )

        # 1. when action is "update" or "remove", object_detection_id must be provided
        # and new_detection_id will be None
        # 2. when action is "add", object_detection_id is None
        # new_detection_id is the next sequence value of new detections across rows
        # 3. otherwise, raise an error
        if object_detection_id is not None and action != "add":
            # no new detection is added
            detection_correction.new_detection_id = None
        elif object_detection_id is None and action != "add":
            raise ValueError(
                "object_detection_id must be provided unless action is 'add'."
            )
        elif object_detection_id is not None and action == "add":
            raise ValueError("object_detection_id must be None when action is 'add'.")
        else:
            # action is "add" and object_detection_id is None
            # get the next sequence value for new_detection_id
            detection_seq = Sequence("new_detection_id_seq")
            next_new_detection_id = session.scalar(select(detection_seq.next_value()))
            detection_correction.new_detection_id = next_new_detection_id

        if last_updated is not None:
            detection_correction.last_updated = last_updated

        session.add(detection_correction)
        # a correction of an already aggregated image changes its daily results
        detection_correction.daily_analysis_warning = (
            daily_analysis_result_crud.commit_with_recompute(session, image_capture_id)
        )
        session.refresh(detection_correction)

        return detection_correction

    def update(
        self, session: Session, detection_correction_id: int, **changes: Any
    ) -> DetectionCorrection | None:
        """Update a detection_correction row and return the refreshed object, or None if missing.
        Its daily_analysis_warning tells if the daily analysis couldn't be updated.

        Low level, for tests and scripts: it doesn't check the row against the
        detection or the user's other corrections. The app should use
        correct_existing_detection or add_user_defined_detection instead."""

        detection_correction = session.get(DetectionCorrection, detection_correction_id)
        if detection_correction is None:
            return None

        # reset daily_analysis_warning to None before updating,
        # as the update may change the daily results
        detection_correction.daily_analysis_warning = None

        non_pk_fk_fields = {
            col.name
            for col in DetectionCorrection.__table__.columns
            if not col.primary_key and not col.foreign_keys
        }

        allowed_fields = non_pk_fk_fields - {
            "new_detection_id",
            "last_updated",
        }
        unexpected_fields = set(changes.keys()) - allowed_fields
        if unexpected_fields:
            raise ValueError(
                f"Unsupported detection_correction fields: {sorted(unexpected_fields)}"
            )

        # raise error if action is updated to "add"
        if "action" in changes and changes["action"] == "add":
            raise ValueError(
                "Direct update of action to 'add' is not allowed. "
                "Use the add() method to create a new detection correction."
            )

        if not changes:
            return detection_correction

        # update last_updated to current timestamp
        detection_correction.last_updated = func.now()

        super().update(
            session,
            detection_correction_id,
            allowed_fields=allowed_fields,
            commit=False,
            **changes,
        )
        detection_correction.daily_analysis_warning = (
            daily_analysis_result_crud.commit_with_recompute(
                session, detection_correction.image_capture_id
            )
        )
        session.refresh(detection_correction)
        return detection_correction

    def delete(self, session: Session, id: int) -> CorrectionDeleteResult:
        """Delete a detection_correction row and rebuild the daily results of its
        image if they used it. The result is true if deleted, and its
        daily_analysis_warning tells if the daily analysis couldn't be updated."""

        detection_correction = session.get(DetectionCorrection, id)
        if detection_correction is None:
            return CorrectionDeleteResult(deleted=False)

        image_capture_id = detection_correction.image_capture_id
        session.delete(detection_correction)
        return CorrectionDeleteResult(
            deleted=True,
            daily_analysis_warning=daily_analysis_result_crud.commit_with_recompute(
                session, image_capture_id
            ),
        )

    def correct_existing_detection(
        self,
        session: Session,
        *,
        app_user_id: int,
        object_detection_id: int | None = None,
        new_detection_id: int | None = None,
        corrected_bbox: Any = None,
        corrected_class: str | None = None,
        corrected_taxonomy_id: int | None = None,
        comment: str | None = None,
        action: Literal["update", "remove"] = "update",
    ) -> DetectionCorrection | CorrectionDeleteResult:
        """Change the box, class or species of a detection, or remove it, in one
        transaction with the daily analysis. Omit corrected_taxonomy_id to keep
        the saved species.

        Give exactly one of object_detection_id, for a detection of a model (A),
        or new_detection_id, for a detection added by a user (B).

        (A) A model detection: the user's correction of it is created or updated, with
        the given action. If corrected_bbox or corrected_class is not given, its
        current value is kept. Updating a removed detection
        brings it back with action "update". The correction is returned.

        (B) An added detection: it has a single row, so the row is updated in place
        and belongs to app_user_id, the latest editor; its action stays "add".
        Removing it deletes the row with its species, and a CorrectionDeleteResult
        is returned.

        Raises ValueError if the detection doesn't exist. Either result has a
        daily_analysis_warning, which tells if the daily analysis couldn't be updated.
        To undo the correction of a model detection, delete it with delete()."""

        if (object_detection_id is None) == (new_detection_id is None):
            raise ValueError(
                "Give exactly one of object_detection_id and new_detection_id."
            )
        if action not in ("update", "remove"):
            raise ValueError("action must be 'update' or 'remove'.")
        if action == "remove" and corrected_taxonomy_id is not None:
            raise ValueError("A removed detection cannot be assigned a species.")

        species_target: ObjectDetection | DetectionCorrection
        if object_detection_id is not None:
            # the lock keeps edits of the same detection from racing each other
            detection = session.get(
                ObjectDetection, object_detection_id, with_for_update=True
            )
            if detection is None:
                raise ValueError(f"Detection {object_detection_id} does not exist.")
            species_target = detection
            correction = session.scalar(
                select(DetectionCorrection).filter_by(
                    object_detection_id=object_detection_id, app_user_id=app_user_id
                )
            )
            if correction is None:
                correction = DetectionCorrection(
                    object_detection_id=detection.id,
                    new_detection_id=None,
                    image_capture_id=detection.image_capture_id,
                    det_model_id=detection.det_model_id,
                    app_user_id=app_user_id,
                    corrected_bbox=detection.bbox,
                    corrected_class=detection.detected_class,
                )
                session.add(correction)
            correction.action = action
        else:
            correction = session.scalar(
                select(DetectionCorrection)
                .filter_by(new_detection_id=new_detection_id)
                .with_for_update()
            )
            if correction is None:
                raise ValueError(f"Added detection {new_detection_id} does not exist.")
            if action == "remove":
                return self.delete(session, correction.id)
            species_target = correction
            correction.app_user_id = app_user_id

        if corrected_taxonomy_id is not None:
            with session.no_autoflush:
                classification_correction_crud._stage_classification_correction(
                    session,
                    detection=species_target,
                    app_user_id=app_user_id,
                    corrected_taxonomy_id=corrected_taxonomy_id,
                )

        if corrected_bbox is not None:
            correction.corrected_bbox = corrected_bbox
        if corrected_class is not None:
            correction.corrected_class = corrected_class
        if comment is not None:
            correction.comment = comment
        correction.last_updated = func.now()

        correction.daily_analysis_warning = (
            daily_analysis_result_crud.commit_with_recompute(
                session, correction.image_capture_id
            )
        )
        session.refresh(correction)
        return correction

    def add_user_defined_detection(
        self,
        session: Session,
        *,
        image_capture_id: int,
        det_model_id: int,
        app_user_id: int,
        corrected_bbox: Any,
        corrected_taxonomy_id: int,
        corrected_class: str = "animal",
        comment: str | None = None,
    ) -> DetectionCorrection:
        """Add a detection missed by the models, together with its species, in one
        transaction with the daily analysis.

        The detection gets a new_detection_id, its species a new_classification_id.
        Both rows get action "add"
        (in detection_correction and classification_correction)

        det_model_id is the detection model the added detection is counted for.
        The daily_analysis_warning of the result tells if the daily analysis couldn't
        be updated. Change its species later with
        classification_correction_crud.correct_existing_classification."""

        correction = DetectionCorrection(
            object_detection_id=None,
            new_detection_id=session.scalar(
                select(Sequence("new_detection_id_seq").next_value())
            ),
            image_capture_id=image_capture_id,
            det_model_id=det_model_id,
            app_user_id=app_user_id,
            corrected_bbox=corrected_bbox,
            corrected_class=corrected_class,
            comment=comment,
            action="add",
        )
        session.add(correction)
        classification_correction_crud._add_user_defined_classification(
            session,
            detection_correction=correction,
            app_user_id=app_user_id,
            corrected_taxonomy_id=corrected_taxonomy_id,
        )

        correction.daily_analysis_warning = (
            daily_analysis_result_crud.commit_with_recompute(session, image_capture_id)
        )
        session.refresh(correction)
        return correction


# create instances of ObjectDetectionCRUD and DetectionCorrectionCRUD to be used in other modules
detection_crud = ObjectDetectionCRUD()
detection_correction_crud = DetectionCorrectionCRUD()
