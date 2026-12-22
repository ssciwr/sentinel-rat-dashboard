from datetime import timedelta
from statistics import fmean

from geoalchemy2 import Geometry
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Interval,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

OWNED_RELATIONSHIP_CASCADE = "all, delete-orphan"

# an event belongs to the daily_analysis_result row of its analysis day, detection
# model and species
EVENTS_OF_RESULT = (
    "and_(DailyAnalysisResult.analysis_day_id == Event.analysis_day_id, "
    "DailyAnalysisResult.det_model_id == Event.det_model_id, "
    "DailyAnalysisResult.taxonomy_id == Event.taxonomy_id)"
)


class Camera(Base):
    """Camera table"""

    __tablename__ = "camera"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # unique, so that a camera can be found by its name, e.g. when importing data
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    location: Mapped[Geometry] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=True)
    installation_date: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    status: Mapped[str] = mapped_column(
        Enum("active", "inactive", "maintenance", name="camera_status"),
        nullable=False,
        default="active",
    )

    # relationship to CameraLocationHistory
    location_history = relationship(
        "CameraLocationHistory",
        back_populates="camera",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to ImageCapture
    images = relationship(
        "ImageCapture", back_populates="camera", cascade=OWNED_RELATIONSHIP_CASCADE
    )

    # relationship to AnalysisDay, whose results and events are deleted with it
    analysis_days = relationship(
        "AnalysisDay",
        back_populates="camera",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to EnvData, deleted with the camera
    env_data = relationship(
        "EnvData",
        back_populates="camera",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )


class CameraLocationHistory(Base):
    """CameraLocationHistory table"""

    __tablename__ = "camera_location_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("camera.id"), nullable=False, index=True
    )
    location: Mapped[Geometry] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326), nullable=False, index=True
    )
    valid_from: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    valid_to: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=True
    )  # Null means still valid

    # relationship to Camera
    camera = relationship(
        "Camera", back_populates="location_history", foreign_keys=[camera_id]
    )


class ImageCapture(Base):
    """Image table"""

    __tablename__ = "image_capture"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("camera.id"), nullable=False, index=True
    )
    image_path: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    captured_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    uploaded_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    location: Mapped[Geometry] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326), nullable=False, index=True
    )  # Fetched from the camera's location at the time of capture, since camera might be moved
    analyzed_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )  # Set when the image is used for daily analysis, NULL means not analyzed yet
    file_status: Mapped[str] = mapped_column(
        Enum("in_watch_folder", "moved", "missing", name="image_file_status"),
        nullable=False,
        default="in_watch_folder",
        index=True,
    )  # moved: moved out of the watch folder by the service, missing: gone otherwise
    stored_path: Mapped[str | None] = mapped_column(
        Text, nullable=True, unique=True, default=None
    )  # Where a moved image is kept on the server, NULL if not moved or not kept

    __table_args__ = (
        # an image can only be moved out of the watch folder once it is analyzed
        CheckConstraint(
            "file_status <> 'moved' OR analyzed_at IS NOT NULL",
            name="ck_image_capture_moved_requires_analyzed",
        ),
        # only moved images can have a stored path
        CheckConstraint(
            "stored_path IS NULL OR file_status = 'moved'",
            name="ck_image_capture_stored_path_requires_moved",
        ),
    )

    # relationship to Camera
    camera = relationship("Camera", back_populates="images", foreign_keys=[camera_id])

    # relationship to ObjectDetection
    object_detections = relationship(
        "ObjectDetection",
        back_populates="image_capture",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to DetectionCorrection
    detection_corrections = relationship(
        "DetectionCorrection",
        back_populates="image_capture",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )


class MLModel(Base):
    """MLModel table"""

    __tablename__ = "ml_model"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=True)
    task: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # e.g., 'detection', 'classification'
    description: Mapped[str] = mapped_column(
        Text, nullable=True
    )  # additional information about the model

    # relationships to ObjectDetection and SpeciesClassification
    object_detections = relationship(
        "ObjectDetection", back_populates="ml_model", cascade=OWNED_RELATIONSHIP_CASCADE
    )
    species_classifications = relationship(
        "SpeciesClassification",
        back_populates="ml_model",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to DetectionCorrection
    detection_corrections = relationship(
        "DetectionCorrection",
        back_populates="ml_model",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to DailyAnalysisResult
    daily_analysis_results = relationship(
        "DailyAnalysisResult",
        back_populates="ml_model",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to Event
    events = relationship(
        "Event",
        back_populates="ml_model",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )


class ObjectDetection(Base):
    """ObjectDetection table"""

    __tablename__ = "object_detection"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    image_capture_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("image_capture.id"), nullable=False, index=True
    )
    det_model_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model.id"), nullable=False, index=True
    )  # detection model used for this detection
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )  # Timestamp when the detection was created
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    bbox: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )  # Store bounding box as JSON
    detected_class: Mapped[str] = mapped_column(
        String(255), nullable=False
    )  # e.g. 'animal'

    # relationship to ImageCapture
    image_capture = relationship(
        "ImageCapture",
        back_populates="object_detections",
        foreign_keys=[image_capture_id],
    )

    # relationship to MLModel
    ml_model = relationship(
        "MLModel", back_populates="object_detections", foreign_keys=[det_model_id]
    )

    # relationship to SpeciesClassification
    species_classifications = relationship(
        "SpeciesClassification",
        back_populates="object_detection",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to DetectionCorrection
    detection_corrections = relationship(
        "DetectionCorrection",
        back_populates="object_detection",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )


class Taxonomy(Base):
    """Taxonomy table"""

    __tablename__ = "taxonomy"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kingdom: Mapped[str] = mapped_column(String(255), nullable=True)
    phylum: Mapped[str] = mapped_column(String(255), nullable=True)
    class_name: Mapped[str] = mapped_column(String(255), nullable=True)
    order: Mapped[str] = mapped_column(String(255), nullable=True)
    family: Mapped[str] = mapped_column(String(255), nullable=True)
    # NULL for a taxon above genus level, e.g. the class "rodent" of a classifier
    genus: Mapped[str | None] = mapped_column(String(255), nullable=True)
    species: Mapped[str] = mapped_column(String(255), nullable=True, index=True)
    common_name: Mapped[str] = mapped_column(String(255), nullable=True)
    is_predator: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, index=True
    )  # True: predator, False: prey, NULL: not assessed yet

    # a taxon is identified by all of its names, since genus and species can both be
    # NULL; NULLs count as equal, so that the same taxon can't be added twice.
    # is_predator is an assessment of the taxon, not part of its identity
    __table_args__ = (
        UniqueConstraint(
            "kingdom",
            "phylum",
            "class_name",
            "order",
            "family",
            "genus",
            "species",
            "common_name",
            name="uq_taxonomy",
            postgresql_nulls_not_distinct=True,
        ),
    )

    # relationship to SpeciesClassification
    species_classifications = relationship(
        "SpeciesClassification",
        back_populates="taxonomy",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to ClassificationCorrection
    classification_corrections = relationship(
        "ClassificationCorrection",
        back_populates="taxonomy",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to DailyAnalysisResult
    daily_analysis_results = relationship(
        "DailyAnalysisResult",
        back_populates="taxonomy",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # relationship to Event
    events = relationship(
        "Event",
        back_populates="taxonomy",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )


class SpeciesClassification(Base):
    """SpeciesClassification table"""

    __tablename__ = "species_classification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_detection_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("object_detection.id"), nullable=False, index=True
    )
    taxonomy_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("taxonomy.id"), nullable=False, index=True
    )
    clas_model_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model.id"), nullable=False, index=True
    )  # classification model used for this classification
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )  # Timestamp when the classification was created
    confidence: Mapped[float] = mapped_column(Float, nullable=False)

    # relationship to ObjectDetection
    object_detection = relationship(
        "ObjectDetection",
        back_populates="species_classifications",
        foreign_keys=[object_detection_id],
    )

    # relationship to Taxonomy
    taxonomy = relationship(
        "Taxonomy", back_populates="species_classifications", foreign_keys=[taxonomy_id]
    )

    # relationship to MLModel
    ml_model = relationship(
        "MLModel",
        back_populates="species_classifications",
        foreign_keys=[clas_model_id],
    )

    # relationship to ClassificationCorrection
    classification_corrections = relationship(
        "ClassificationCorrection",
        back_populates="species_classification",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )


class AppUser(Base):
    """User table"""

    __tablename__ = "app_user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=True)
    # hashed or encrypted password, never plain text; handled by the R dashboard
    password: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # relationship to DetectionCorrection
    detection_corrections = relationship(
        "DetectionCorrection", back_populates="user", cascade=OWNED_RELATIONSHIP_CASCADE
    )

    # relationship to ClassificationCorrection
    classification_corrections = relationship(
        "ClassificationCorrection",
        back_populates="user",
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )


class DetectionCorrection(Base):
    """Detection Correction table"""

    __tablename__ = "detection_correction"

    # not a column: set per instance, a message for the user after this correction was
    # saved, e.g. if the daily analysis couldn't be updated, None if nothing to tell
    daily_analysis_warning = None

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    object_detection_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("object_detection.id"), nullable=True, index=True
    )
    # in case a new detection is added,
    # object_detection_id will be null, and new_detection_id will be set
    new_detection_id: Mapped[int | None] = mapped_column(
        Integer().evaluates_none(),  # Use evaluates_none() to allow None values
        Sequence(
            "new_detection_id_seq"
        ),  # Use a sequence for generating new detection IDs
        nullable=True,
        index=True,
        unique=True,
    )
    # repeat image_capture_id and det_model_id in case a new detection is added
    image_capture_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("image_capture.id"), nullable=False, index=True
    )
    det_model_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model.id"), nullable=False, index=True
    )
    app_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("app_user.id"), nullable=False, index=True
    )
    corrected_bbox: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )  # Store corrected bounding box as JSON
    corrected_class: Mapped[str] = mapped_column(
        String(255), nullable=False
    )  # e.g. 'animal'
    comment: Mapped[str] = mapped_column(Text, nullable=True)
    last_updated: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )  # Timestamp when the correction was made
    action: Mapped[str] = mapped_column(
        Enum("add", "remove", "update", name="detection_correction_action"),
        nullable=False,
    )  # Action taken: add, remove, or update the detection

    # relationship to ObjectDetection
    object_detection = relationship(
        "ObjectDetection",
        back_populates="detection_corrections",
        foreign_keys=[object_detection_id],
    )

    # relationship to AppUser
    user = relationship(
        "AppUser", back_populates="detection_corrections", foreign_keys=[app_user_id]
    )

    # relationship to ImageCapture
    image_capture = relationship(
        "ImageCapture",
        back_populates="detection_corrections",
        foreign_keys=[image_capture_id],
    )

    # relationship to MLModel
    ml_model = relationship(
        "MLModel", back_populates="detection_corrections", foreign_keys=[det_model_id]
    )

    # relationship to ClassificationCorrection for new_detection_id
    classification_corrections = relationship(
        "ClassificationCorrection",
        back_populates="detection_correction",
        primaryjoin=(
            "DetectionCorrection.new_detection_id == "
            "foreign(ClassificationCorrection.new_obj_det_id)"
        ),
        cascade=OWNED_RELATIONSHIP_CASCADE,
    )

    # unique constraint
    __table_args__ = (
        # store only the lastest correction of user for a given object_detection_id
        UniqueConstraint(
            "object_detection_id",
            "app_user_id",
            name="uq_detection_correction_obj_detection_user",
        ),
        # same for user and new_detection_id
        UniqueConstraint(
            "new_detection_id",
            "app_user_id",
            name="uq_detection_correction_new_detection_user",
        ),
        # a correction is either of a model detection or an added detection
        CheckConstraint(
            "(object_detection_id IS NULL) <> (new_detection_id IS NULL)",
            name="ck_detection_correction_one_target",
        ),
    )


class ClassificationCorrection(Base):
    """Classification Correction table"""

    __tablename__ = "classification_correction"

    # not a column: set per instance, a message for the user after this correction was
    # saved, e.g. if the daily analysis couldn't be updated, None if nothing to tell
    daily_analysis_warning = None

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    species_classification_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("species_classification.id"), nullable=True, index=True
    )
    # if a new detection is added, a new classification will be created
    new_obj_det_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("detection_correction.new_detection_id"),
        nullable=True,
        index=True,
    )
    new_classification_id: Mapped[int | None] = mapped_column(
        Integer().evaluates_none(),  # Use evaluates_none() to allow None values
        Sequence(
            "new_classification_id_seq"
        ),  # Use a sequence for generating new classification IDs
        nullable=True,
        unique=True,
        index=True,
    )
    app_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("app_user.id"), nullable=False, index=True
    )
    corrected_taxonomy_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("taxonomy.id"), nullable=False, index=True
    )
    comment: Mapped[str] = mapped_column(Text, nullable=True)
    last_updated: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )  # Timestamp when the correction was made
    action: Mapped[str] = mapped_column(
        Enum("add", "update", name="classification_correction_action"),
        nullable=False,
    )  # Action taken: add or update the classification

    # relationship to SpeciesClassification
    species_classification = relationship(
        "SpeciesClassification",
        back_populates="classification_corrections",
        foreign_keys=[species_classification_id],
    )

    # relationship to Taxonomy
    taxonomy = relationship(
        "Taxonomy",
        back_populates="classification_corrections",
        foreign_keys=[corrected_taxonomy_id],
    )

    # relationship to AppUser
    user = relationship(
        "AppUser",
        back_populates="classification_corrections",
        foreign_keys=[app_user_id],
    )

    # relationship to DetectionCorrection for new_obj_det_id
    detection_correction = relationship(
        "DetectionCorrection",
        back_populates="classification_corrections",
        primaryjoin=(
            "DetectionCorrection.new_detection_id == "
            "foreign(ClassificationCorrection.new_obj_det_id)"
        ),
    )

    # unique constraint
    __table_args__ = (
        # store only the lastest correction of user for a given species_classification_id
        UniqueConstraint(
            "species_classification_id",
            "app_user_id",
            name="uq_classification_correction_species_classification_user",
        ),
        # same for user and new_classification_id
        UniqueConstraint(
            "new_classification_id",
            "app_user_id",
            name="uq_classification_correction_new_classification_user",
        ),
        # a correction is either of a model classification or of an added detection
        CheckConstraint(
            "(species_classification_id IS NULL) <> (new_obj_det_id IS NULL)",
            name="ck_classification_correction_one_target",
        ),
        # only a classification of an added detection gets a new_classification_id
        CheckConstraint(
            "(new_obj_det_id IS NULL) = (new_classification_id IS NULL)",
            name="ck_classification_correction_new_id_with_added_detection",
        ),
    )


class AnalysisDay(Base):
    """A day of a camera that has been analyzed.

    A day runs from ANALYSIS_TIME on its date to ANALYSIS_TIME on the next date (see
    day_bounds in analysis_result.py). A species without a row in
    daily_analysis_result for an analyzed day had no events on it; a day without a
    row here has not been analyzed yet."""

    __tablename__ = "analysis_day"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("camera.id"), nullable=False, index=True
    )
    # start of the day; the day ends at the start of the next one
    start_time: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    # confidence thresholds the day was analyzed with, 0.0 keeps all results; images
    # that arrive late are analyzed with the same ones
    det_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    clas_threshold: Mapped[float] = mapped_column(Float, nullable=False)
    # number of analyzed images of the camera and day, including those without results;
    # fewer images in image_capture means some were deleted, so the day can't be rebuilt
    image_count: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("camera_id", "start_time", name="uq_analysis_day"),
        CheckConstraint("image_count >= 0", name="ck_analysis_day_image_count"),
        CheckConstraint(
            "det_threshold BETWEEN 0 AND 1",
            name="ck_analysis_day_det_threshold_range",
        ),
        CheckConstraint(
            "clas_threshold BETWEEN 0 AND 1",
            name="ck_analysis_day_clas_threshold_range",
        ),
    )

    # relationship to Camera
    camera = relationship(
        "Camera", back_populates="analysis_days", foreign_keys=[camera_id]
    )

    # the results and events of the day, deleted with this row
    daily_analysis_results = relationship(
        "DailyAnalysisResult",
        back_populates="analysis_day",
        cascade=OWNED_RELATIONSHIP_CASCADE,
        passive_deletes=True,
    )
    events = relationship(
        "Event",
        back_populates="analysis_day",
        cascade=OWNED_RELATIONSHIP_CASCADE,
        passive_deletes=True,
    )


class DailyAnalysisResult(Base):
    """Events of one species per analyzed day (camera and day) and detection model,
    summarized.

    The camera, start of the day and thresholds are those of its analysis_day row.
    The events it summarizes are the rows in `event` of the same analysis day,
    detection model and species."""

    __tablename__ = "daily_analysis_result"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # the analyzed day (camera, start of the day, thresholds) of this row
    analysis_day_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("analysis_day.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # detection model whose detections are counted; counts of different detection
    # models must not be summed, since the same animal is counted once per model
    det_model_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model.id"), nullable=False, index=True
    )
    taxonomy_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("taxonomy.id"), nullable=False, index=True
    )
    # number of events of the day, i.e. rows in `event` of the same analysis day,
    # detection model and species
    event_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # sum of the durations of the events of the day
    total_event_duration: Mapped[timedelta] = mapped_column(Interval, nullable=False)
    # event with the longest duration, and event with the highest MaxN
    most_active_event_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "event.id",
            name="fk_daily_analysis_most_active_event",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
    most_busy_event_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "event.id",
            name="fk_daily_analysis_most_busy_event",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "analysis_day_id",
            "det_model_id",
            "taxonomy_id",
            name="uq_daily_analysis",
        ),
        # an event is the most active (most busy) event of at most one row;
        # several NULLs are allowed
        UniqueConstraint(
            "most_active_event_id", name="uq_daily_analysis_most_active_event"
        ),
        UniqueConstraint(
            "most_busy_event_id", name="uq_daily_analysis_most_busy_event"
        ),
        # a day without events has no row
        CheckConstraint("event_count >= 1", name="ck_daily_analysis_event_count"),
    )

    # relationship to AnalysisDay
    analysis_day = relationship(
        "AnalysisDay",
        back_populates="daily_analysis_results",
        foreign_keys=[analysis_day_id],
    )

    # relationship to Taxonomy
    taxonomy = relationship(
        "Taxonomy", back_populates="daily_analysis_results", foreign_keys=[taxonomy_id]
    )

    # relationship to MLModel
    ml_model = relationship(
        "MLModel", back_populates="daily_analysis_results", foreign_keys=[det_model_id]
    )

    # the events summarized by this row: those of the same analysis day, detection
    # model and species; read only, the events belong to (and are deleted with) the
    # analysis day
    events = relationship(
        "Event",
        primaryjoin=EVENTS_OF_RESULT,
        foreign_keys="[Event.analysis_day_id, Event.det_model_id, Event.taxonomy_id]",
        order_by="Event.start_time",
        viewonly=True,
    )

    most_active_event = relationship("Event", foreign_keys=[most_active_event_id])
    most_busy_event = relationship("Event", foreign_keys=[most_busy_event_id])

    @property
    def avg_confidence(self) -> float:
        """Average of the avg_confidence of the events. Every event counts the same,
        however many images it has."""

        return fmean(event.avg_confidence for event in self.events)


class Event(Base):
    """An event: images of one species from one camera, with no gap longer than
    EVENT_GAP between two of them, as seen by one detection model.

    The camera and thresholds are those of its analysis_day row."""

    __tablename__ = "event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # the analyzed day (camera, thresholds) the event belongs to: the day it starts in
    analysis_day_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("analysis_day.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # capture times of the first and the last image of the event
    start_time: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    end_time: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    # end_time - start_time, or SINGLE_IMAGE_EVENT_LENGTH if they are equal, e.g. for
    # an event of one image
    duration: Mapped[timedelta] = mapped_column(Interval, nullable=False)
    det_model_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ml_model.id"), nullable=False, index=True
    )
    taxonomy_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("taxonomy.id"), nullable=False, index=True
    )
    # MaxN: the highest number of animals of the species in a single image of the
    # event, so that an animal seen in several images counts once
    max_n: Mapped[int] = mapped_column(Integer, nullable=False)
    # number of the species in the event, over all of its images:
    # the winning classification of each detection, or a species set by a user
    taxonomy_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # average classification confidence (1.0 for a species set by a user)
    avg_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    # number of images in the event
    image_count: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "analysis_day_id",
            "start_time",
            "det_model_id",
            "taxonomy_id",
            name="uq_event",
        ),
        CheckConstraint("end_time >= start_time", name="ck_event_time_order"),
        CheckConstraint("max_n >= 1", name="ck_event_max_n"),
        CheckConstraint(
            "taxonomy_count >= max_n",
            name="ck_event_taxonomy_count",
        ),
        CheckConstraint("image_count >= 1", name="ck_event_image_count"),
    )

    # the row in daily_analysis_result that summarizes this event; read only
    daily_analysis_result = relationship(
        "DailyAnalysisResult",
        primaryjoin=EVENTS_OF_RESULT,
        foreign_keys="[Event.analysis_day_id, Event.det_model_id, Event.taxonomy_id]",
        uselist=False,
        viewonly=True,
    )

    # relationship to AnalysisDay
    analysis_day = relationship(
        "AnalysisDay", back_populates="events", foreign_keys=[analysis_day_id]
    )

    # relationship to Taxonomy
    taxonomy = relationship(
        "Taxonomy", back_populates="events", foreign_keys=[taxonomy_id]
    )

    # relationship to MLModel
    ml_model = relationship(
        "MLModel", back_populates="events", foreign_keys=[det_model_id]
    )


class EnvVariable(Base):
    """A daily statistic of an environmental variable measured by sensors connected
    to the cameras, e.g. the mean, min and max of temperature, or the total of
    precipitation. Each statistic of a variable is one row."""

    __tablename__ = "env_variable"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # e.g. "temperature", matched against the CSV columns when importing
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)

    # how the 10-minute readings of a day are aggregated into the daily value
    daily_stat: Mapped[str] = mapped_column(
        Enum("mean", "min", "max", "total", name="env_daily_stat"), nullable=False
    )

    # unit of the readings and of the daily value, e.g. "°C", "%", "mm"
    unit: Mapped[str] = mapped_column(String(50), nullable=False)

    description: Mapped[str] = mapped_column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("name", "daily_stat", name="uq_env_variable"),)

    # relationship to EnvData, whose rows are deleted with this variable
    env_data = relationship(
        "EnvData",
        back_populates="env_variable",
        cascade=OWNED_RELATIONSHIP_CASCADE,
        passive_deletes=True,
    )


class EnvData(Base):
    """Daily environmental data of a camera, one row per camera, variable statistic
    and analysis day.

    The 10-minute sensor readings of a variable on a day are aggregated into one
    value per statistic of the variable in env_variable. A day runs from
    ANALYSIS_TIME on its date to ANALYSIS_TIME on the next date (see day_bounds in
    analysis_result.py), so start_time matches the one of the analysis_day row of
    the same camera and day. A day without readings of a variable has no row for
    it."""

    __tablename__ = "env_data"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    camera_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("camera.id"), nullable=False, index=True
    )

    env_variable_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("env_variable.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # start of the analysis day; the day ends at the start of the next one
    start_time: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    # the daily statistic of the readings, in the unit of the variable
    value: Mapped[float] = mapped_column(Float, nullable=False)

    # number of readings aggregated into this value; a full day has about 144 (one
    # every 10 minutes), fewer means part of the day is missing
    reading_count: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "camera_id", "env_variable_id", "start_time", name="uq_env_data"
        ),
        CheckConstraint("reading_count > 0", name="ck_env_data_reading_count"),
    )

    # relationship to Camera
    camera = relationship("Camera", back_populates="env_data", foreign_keys=[camera_id])

    # relationship to EnvVariable
    env_variable = relationship(
        "EnvVariable", back_populates="env_data", foreign_keys=[env_variable_id]
    )


class Field(Base):
    """A field in the study area, such as a crop field, where habitat events like
    cultivation or harvesting happen.

    A camera watches the field whose boundary covers its location, which is found
    with a spatial query (ST_Covers), so moving a camera needs no update here."""

    __tablename__ = "field"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)

    # boundary of the field, in the same coordinate system as camera.location;
    # geoalchemy2 creates a spatial (GiST) index for it
    boundary: Mapped[Geometry] = mapped_column(
        Geometry(geometry_type="POLYGON", srid=4326), nullable=False
    )

    description: Mapped[str] = mapped_column(Text, nullable=True)

    # relationship to HabitatEvent, whose rows are deleted with this field
    habitat_events = relationship(
        "HabitatEvent",
        back_populates="field",
        cascade=OWNED_RELATIONSHIP_CASCADE,
        passive_deletes=True,
    )


class HabitatEventType(Base):
    """A type of habitat event, such as cultivation or harvesting."""

    __tablename__ = "habitat_event_type"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)

    description: Mapped[str] = mapped_column(Text, nullable=True)

    # relationship to HabitatEvent, whose rows are deleted with this type
    habitat_events = relationship(
        "HabitatEvent",
        back_populates="event_type",
        cascade=OWNED_RELATIONSHIP_CASCADE,
        passive_deletes=True,
    )


class HabitatEvent(Base):
    """A habitat event on a field, such as a cultivation or harvesting period, from
    start_time to end_time."""

    __tablename__ = "habitat_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    field_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("field.id", ondelete="CASCADE"), nullable=False
    )

    event_type_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("habitat_event_type.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    start_time: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    end_time: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "field_id", "event_type_id", "start_time", name="uq_habitat_event"
        ),
        CheckConstraint("end_time > start_time", name="ck_habitat_event_period"),
        # events of a field overlapping a period: start_time < :end AND
        # end_time > :start
        Index("ix_habitat_event_period", "field_id", "start_time", "end_time"),
    )

    # relationship to Field
    field = relationship(
        "Field", back_populates="habitat_events", foreign_keys=[field_id]
    )

    # relationship to HabitatEventType
    event_type = relationship(
        "HabitatEventType",
        back_populates="habitat_events",
        foreign_keys=[event_type_id],
    )
