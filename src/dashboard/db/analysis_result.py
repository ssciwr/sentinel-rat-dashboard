"""CRUD helpers for the daily_analysis_result table, and the daily analysis that
fills it together with the analysis_day and event tables"""

import os
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from sqlalchemy import Interval, func, literal, select, text
from sqlalchemy.orm import Session, selectinload

from dashboard.db.crud import CRUDBase

from . import utils
from .analysis_day import analysis_day_crud
from .data_model import (
    AnalysisDay,
    ClassificationCorrection,
    DailyAnalysisResult,
    DetectionCorrection,
    Event,
    ImageCapture,
    ObjectDetection,
    SpeciesClassification,
)
from .event import EventPart, event_crud, merge_into_events

# timezone in which a day starts and ends, i.e. the timezone of the cameras
ANALYSIS_TZ = os.getenv("ANALYSIS_TZ", "Europe/Berlin")


def parse_analysis_time(value: str) -> time:
    """Parse a local time of day like "12:00" for ANALYSIS_TIME.
    Raises ValueError if it is not a time without timezone."""

    try:
        day_start = time.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(
            f"ANALYSIS_TIME must be a time like 12:00, got {value!r}"
        ) from exc
    if day_start.tzinfo is not None:
        raise ValueError(
            f"ANALYSIS_TIME must not have a timezone (see ANALYSIS_TZ), got {value!r}"
        )
    return day_start


# local time (in ANALYSIS_TZ) at which the daily analysis runs, which is also when an
# analysis day starts and ends: each run covers the day since the previous run. By
# default noon, so a day runs from noon to noon of the next date and a whole night
# falls into one day. The day is named after the date it starts on.
DAY_START = parse_analysis_time(os.getenv("ANALYSIS_TIME", "12:00"))
_DAY_START_OFFSET = timedelta(
    hours=DAY_START.hour,
    minutes=DAY_START.minute,
    seconds=DAY_START.second,
    microseconds=DAY_START.microsecond,
)


# confidence of a species set by a user correction
CORRECTED_CONFIDENCE = 1.0

# environment variables with the global confidence thresholds of all models
DET_CONF_THRESHOLD_ENV = "DET_CONF_THRESHOLD"
CLAS_CONF_THRESHOLD_ENV = "CLAS_CONF_THRESHOLD"

# threshold if none is given, keeps all results
NO_THRESHOLD = 0.0


class DeletedImagesError(ValueError):
    """A camera and day can't be rebuilt, since some of its images were deleted
    and their results would be lost."""

    def __init__(self, day: date, camera_id: int, expected: int, found: int):
        super().__init__(
            f"Cannot recompute {day} of camera {camera_id}: {expected - found} of its "
            f"{expected} analyzed image(s) are gone, and their results would be lost."
        )
        self.day = day
        self.camera_id = camera_id


@dataclass(frozen=True)
class CorrectionDeleteResult:
    """Result of deleting a correction. It is true if the correction was deleted.
    daily_analysis_warning is a message for the user, or None if there is nothing
    to tell, like the attribute of the same name of a correction that was saved."""

    deleted: bool
    daily_analysis_warning: str | None = None

    def __bool__(self) -> bool:
        return self.deleted


class RecomputeAllResult(NamedTuple):
    """The (day, camera_id) pairs that recompute_all rebuilt or left as they were."""

    recomputed: list[tuple[date, int]]
    skipped: list[tuple[date, int]]


def _zone(tz: str | ZoneInfo | None) -> ZoneInfo:
    if tz is None:
        tz = ANALYSIS_TZ
    return tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz)


def day_bounds(
    day: date, tz: str | ZoneInfo | None = None
) -> tuple[datetime, datetime]:
    """Return the start (inclusive) and end (exclusive) of a day in a timezone:
    from DAY_START on the day to DAY_START on the next date.
    tz defaults to ANALYSIS_TZ."""

    zone = _zone(tz)
    start = datetime.combine(day, DAY_START, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), DAY_START, tzinfo=zone)
    return start, end


def day_of(moment: datetime, tz: str | ZoneInfo | None = None) -> date:
    """Return the day (see day_bounds) that a moment falls into.
    tz defaults to ANALYSIS_TZ."""

    # shift the local wall time, so that DAY_START becomes midnight
    return (moment.astimezone(_zone(tz)) - _DAY_START_OFFSET).date()


def _sql_day_of(column, zone: ZoneInfo):
    """SQL expression of day_of for a timestamptz column."""

    # timezone() gives the local wall time, as in day_of
    return func.date(
        func.timezone(zone.key, column) - literal(_DAY_START_OFFSET, Interval())
    )


def _checked_threshold(name: str, threshold: float) -> float:
    if not 0 <= threshold <= 1:
        raise ValueError(f"{name} must be between 0 and 1, got {threshold!r}")
    return threshold


def _env_threshold(name: str) -> float:
    """Return the threshold in an environment variable, NO_THRESHOLD if it is not set
    or empty."""

    value = os.getenv(name, "").strip()
    if not value:
        return NO_THRESHOLD
    try:
        threshold = float(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {value!r}") from exc
    return _checked_threshold(name, threshold)


def _resolve_thresholds(
    det_threshold: float | None, clas_threshold: float | None
) -> tuple[float, float]:
    """Return the (detection, classification) thresholds to use: the given ones,
    else the ones in the environment variables, else NO_THRESHOLD.
    Raises ValueError if a threshold used is not a number between 0 and 1."""

    return (
        (
            _env_threshold(DET_CONF_THRESHOLD_ENV)
            if det_threshold is None
            else _checked_threshold("det_threshold", det_threshold)
        ),
        (
            _env_threshold(CLAS_CONF_THRESHOLD_ENV)
            if clas_threshold is None
            else _checked_threshold("clas_threshold", clas_threshold)
        ),
    )


def _lock_day(session: Session, day: date) -> None:
    """Wait until no other transaction aggregates the same day,
    then hold the lock until the current transaction ends."""

    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('daily_analysis_result'), :day)"),
        {"day": day.toordinal()},
    )


def _latest[Correction: (DetectionCorrection, ClassificationCorrection)](
    corrections: list[Correction],
) -> Correction | None:
    """Return the correction with the latest last_updated, or None if there is none.
    Corrections of different users on the same item compete; ties go to the newest row.
    """

    return max(corrections, key=lambda c: (c.last_updated, c.id), default=None)


def _detection_species(
    detection: ObjectDetection, det_threshold: float, clas_threshold: float
) -> tuple[int, float] | None:
    """Return (taxonomy_id, confidence) of a model detection after user corrections,
    or None if the detection was removed, has no species or is below a threshold.

    Thresholds only filter model results, and a result at a threshold is kept.
    A species set by a user always counts, and a detection confirmed by a user
    skips det_threshold, but its classifications still have to meet clas_threshold."""

    correction = _latest(detection.detection_corrections)
    if correction is not None and correction.action == "remove":
        return None

    # a species set on one of the classifications or on the detection itself
    classification_correction = _latest(
        [
            correction
            for classification in detection.species_classifications
            for correction in classification.classification_corrections
        ]
        + list(detection.classification_corrections)
    )
    if classification_correction is not None:
        return classification_correction.corrected_taxonomy_id, CORRECTED_CONFIDENCE

    if correction is None and detection.confidence < det_threshold:
        return None

    # the most confident classification wins, also across classification models
    top = max(
        (
            classification
            for classification in detection.species_classifications
            if classification.confidence >= clas_threshold
        ),
        key=lambda classification: classification.confidence,
        default=None,
    )
    if top is None:
        return None
    return top.taxonomy_id, top.confidence


def _added_detection_species(
    correction: DetectionCorrection,
) -> tuple[int, float] | None:
    """Return (taxonomy_id, confidence) of a detection added by a user,
    or None if it was removed again or has no species."""

    if correction.action == "remove":
        return None

    classification_correction = _latest(correction.classification_corrections)
    # usually, users have to specify a species when adding a new detection
    if classification_correction is None:
        return None
    return classification_correction.corrected_taxonomy_id, CORRECTED_CONFIDENCE


def _image_species(
    image: ImageCapture, det_threshold: float, clas_threshold: float
) -> list[tuple[int, int, float]]:
    """Return (det_model_id, taxonomy_id, confidence) of every detection in an image
    that has a species after user corrections and confidence thresholds.

    Detections of different detection models can't be matched to each other,
    so each detection model is counted separately."""

    species = [
        (
            detection.det_model_id,
            _detection_species(detection, det_threshold, clas_threshold),
        )
        for detection in image.object_detections
    ]
    # an added detection (made by users) belongs to the detection model it was added for
    species += [
        (correction.det_model_id, _added_detection_species(correction))
        for correction in image.detection_corrections
        if correction.new_detection_id is not None
    ]
    return [(det_model_id, *item) for det_model_id, item in species if item is not None]


def _refuse_deleted_images(
    day: date,
    analysis_days: dict[int, AnalysisDay],
    analyzed_counts: dict[int, int],
) -> None:
    """Raise DeletedImagesError if a camera has fewer analyzed images than its
    analysis day was computed from, since rebuilding it would lose the results of the
    others."""

    for camera, analysis_day in analysis_days.items():
        analyzed_count = analyzed_counts.get(camera, 0)
        if analyzed_count < analysis_day.image_count:
            raise DeletedImagesError(
                day, camera, analysis_day.image_count, analyzed_count
            )


def _image_counts(
    images: list[ImageCapture],
    analysis_days: dict[int, AnalysisDay],
    analyzed_counts: dict[int, int],
    recompute: bool,
) -> dict[int, int]:
    """Return the number of analyzed images per camera after this aggregation."""

    new_counts = Counter(
        image.camera_id for image in images if image.analyzed_at is None
    )

    image_counts = {}
    for camera in {*analysis_days, *analyzed_counts, *new_counts}:
        if recompute:
            # a rebuild recounts everything, deletions were refused before
            already_counted = analyzed_counts.get(camera, 0)
        elif camera in analysis_days:
            # keep counting from the stored number, so that deletions stay detectable
            already_counted = analysis_days[camera].image_count
        else:
            # (i) not analyzed yet or (ii) legacy data, before analysis_day table existed
            already_counted = analyzed_counts.get(camera, 0)
        image_counts[camera] = already_counted + new_counts[camera]
    return image_counts


# (det_model_id, taxonomy_id) -> parts of events of one camera and day
type _Parts = defaultdict[tuple[int, int], list[EventPart]]


def _image_parts(
    images: list[ImageCapture],
    thresholds_of_camera: Callable[[int], tuple[float, float]],
) -> defaultdict[int, _Parts]:
    """Return the parts of events in the images, per camera: one part per image,
    detection model and species, with the confidences of its detections."""

    parts: defaultdict[int, _Parts] = defaultdict(lambda: defaultdict(list))
    for image in images:
        confidences: defaultdict[tuple[int, int], list[float]] = defaultdict(list)
        for det_model_id, taxonomy_id, confidence in _image_species(
            image, *thresholds_of_camera(image.camera_id)
        ):
            confidences[(det_model_id, taxonomy_id)].append(confidence)
        for key, values in confidences.items():
            parts[image.camera_id][key].append(
                EventPart.of_image(image.captured_at, values)
            )
    return parts


def _summary(
    analysis_day_id: int, det_model_id: int, taxonomy_id: int, events: list[Event]
) -> DailyAnalysisResult:
    """Return the daily_analysis_result row of the events (oldest first) of one
    analysis day, detection model and species. Ties of the most active and the most
    busy event go to the earliest one."""

    return DailyAnalysisResult(
        analysis_day_id=analysis_day_id,
        det_model_id=det_model_id,
        taxonomy_id=taxonomy_id,
        event_count=len(events),
        total_event_duration=sum((event.duration for event in events), timedelta()),
        most_active_event=max(events, key=lambda event: event.duration),
        most_busy_event=max(events, key=lambda event: event.max_n),
    )


def _mark_as_analyzed(images: list[ImageCapture]) -> None:
    """Set analyzed_at, keeping the time an image was first analyzed if it is
    recomputed."""

    analyzed_at = datetime.now(UTC)
    for image in images:
        if image.analyzed_at is None:
            image.analyzed_at = analyzed_at


class DailyAnalysisResultCRUD(CRUDBase[DailyAnalysisResult]):
    """CRUD helpers for the daily_analysis_result table"""

    def __init__(self):
        super().__init__(DailyAnalysisResult)

    def select(self, session: Session) -> list[DailyAnalysisResult]:
        """Return all rows ordered by primary key, with their analysis days and events
        loaded at once, since the dashboard reads them for every row."""

        statement = (
            select(DailyAnalysisResult)
            .options(
                selectinload(DailyAnalysisResult.analysis_day),
                selectinload(DailyAnalysisResult.events),
            )
            .order_by(DailyAnalysisResult.id)
        )
        return list(session.scalars(statement).all())

    def compute_daily_results(
        self,
        session: Session,
        day: date,
        tz: str | ZoneInfo | None = None,
        *,
        camera_id: int | None = None,
        recompute: bool = False,
        keep_thresholds: bool = False,
        commit: bool = True,
        det_threshold: float | None = None,
        clas_threshold: float | None = None,
    ) -> list[DailyAnalysisResult]:
        """Group the detections of the images captured on a day into events and mark
        the images as analyzed (set analyzed_at).

        Per camera with images, it writes:
        * an `analysis_day` row (thresholds and number of analyzed images),
        * an `event` row per event of a detection model and species, and
        * a `daily_analysis_result` row per detection model and species with events.

        An event is a run of images with the species, with no gap longer than
        `EVENT_GAP` between two of them. Events are cut at the end of the day.

        The day runs from `DAY_START` (`ANALYSIS_TIME`, by default noon) on `day`
        to `DAY_START` on the next date in `tz` (defaults to `ANALYSIS_TZ`), see `day_bounds`.
        User corrections override the model results; per item, the latest one wins.

        Model results below a confidence threshold are left out, and each analysis day
        stores the thresholds it was computed with.

        By default, only images not aggregated yet (`analyzed_at` is NULL) are used,
        and they are merged into the stored events of the day, which can join
        events.

        Images of a camera that already has an analysis day use its
        thresholds, so that the stored thresholds stay true for all of its events.

        With `recompute=True`, all images of the day are used and the events of the day
        are rebuilt with the thresholds of this call, also from images moved out of the
        watch folder, as their results stay in the database.

        Raises `DeletedImagesError` if some analyzed images were deleted,
        since their results would be lost.

        With `keep_thresholds=True` as well, a camera that has an analysis day keeps its
        thresholds, e.g. when a user correction rebuilds it.

        With `commit=False`, the changes are only flushed, so the caller can commit
        them together with other changes (e.g. the correction that caused them).

        `det_threshold` and `clas_threshold` default to the environment variables
        `DET_CONF_THRESHOLD` and `CLAS_CONF_THRESHOLD`, and then to `0.0`. A threshold that
        is not a number between 0 and 1 raises `ValueError`, and nothing is changed.

        Returns the `daily_analysis_result` rows of the day (of camera_id, if given).
        """

        thresholds = _resolve_thresholds(det_threshold, clas_threshold)

        start, end = day_bounds(day, tz)
        try:
            self._aggregate(
                session,
                day,
                start,
                end,
                camera_id,
                recompute,
                keep_thresholds,
                thresholds,
            )
        except Exception:
            if commit:
                session.rollback()
            raise

        if commit:
            utils.commit(session)
        return self.get_by_start(session, start, camera_id)

    def get_by_start(
        self, session: Session, start_time: datetime, camera_id: int | None = None
    ) -> list[DailyAnalysisResult]:
        """Return the rows of the analysis days that start at start_time (of
        camera_id, if given), ordered by camera, detection model and species."""

        statement = (
            select(DailyAnalysisResult)
            .join(DailyAnalysisResult.analysis_day)
            .where(AnalysisDay.start_time == start_time)
        )
        if camera_id is not None:
            statement = statement.where(AnalysisDay.camera_id == camera_id)
        statement = statement.order_by(
            AnalysisDay.camera_id,
            DailyAnalysisResult.det_model_id,
            DailyAnalysisResult.taxonomy_id,
        ).execution_options(populate_existing=True)
        return list(session.scalars(statement).all())

    def _aggregate(
        self,
        session: Session,
        day: date,
        start: datetime,
        end: datetime,
        camera_id: int | None,
        recompute: bool,
        keep_thresholds: bool,
        thresholds: tuple[float, float],
    ) -> None:
        """See `compute_daily_results` for description of the arguments."""

        _lock_day(session, day)

        images = self._images_to_aggregate(session, start, end, camera_id, recompute)
        analysis_days = {
            analysis_day.camera_id: analysis_day
            for analysis_day in analysis_day_crud.get_by_start(
                session, start, camera_id
            )
        }
        analyzed_counts = self._analyzed_image_counts(session, start, end, camera_id)
        if recompute:
            _refuse_deleted_images(day, analysis_days, analyzed_counts)
        image_counts = _image_counts(images, analysis_days, analyzed_counts, recompute)

        # camera_id -> (det_threshold, clas_threshold) of its analysis day
        kept_thresholds = (
            {
                camera: (analysis_day.det_threshold, analysis_day.clas_threshold)
                for camera, analysis_day in analysis_days.items()
            }
            if keep_thresholds or not recompute
            else {}
        )

        def thresholds_of_camera(camera: int) -> tuple[float, float]:
            return kept_thresholds.get(camera, thresholds)

        parts = _image_parts(images, thresholds_of_camera)

        # a rebuild also covers analysis days whose images all have no results now
        cameras = {image.camera_id for image in images}
        if recompute:
            cameras |= set(analysis_days)
        for camera in sorted(cameras):
            analysis_day = analysis_days.get(camera)
            if analysis_day is None:
                analysis_day = AnalysisDay(camera_id=camera, start_time=start)
                session.add(analysis_day)  # update analysis_day table
            analysis_day.det_threshold, analysis_day.clas_threshold = (
                thresholds_of_camera(camera)
            )
            analysis_day.image_count = image_counts.get(camera, 0)
            # update event and daily_analysis_result tables
            self._write_events(session, analysis_day, parts[camera], recompute)

        _mark_as_analyzed(images)
        session.flush()

    def _write_events(
        self,
        session: Session,
        analysis_day: AnalysisDay,
        parts: _Parts,
        recompute: bool,
    ) -> None:
        """Replace the events and results of an analysis day with the ones merged
        from the parts, and from its stored events unless recompute is set."""

        if analysis_day.id is None:
            session.flush()  # a new analysis day needs its id
        elif not parts and not recompute:
            return  # nothing new, keep the stored events
        else:
            if not recompute:
                # merge the stored events into the parts, so that they can join events
                for event in event_crud.get_by_analysis_day(session, analysis_day.id):
                    parts[(event.det_model_id, event.taxonomy_id)].append(
                        EventPart.of_event(event)
                    )
            analysis_day_crud.clear_results(session, analysis_day.id)
            # the collections may still hold the deleted rows
            # expire the attributes
            session.expire(analysis_day, ["events", "daily_analysis_results"])

        for (det_model_id, taxonomy_id), key_parts in sorted(parts.items()):
            events = [
                Event(
                    analysis_day_id=analysis_day.id,
                    start_time=part.start_time,
                    end_time=part.end_time,
                    duration=part.duration,
                    det_model_id=det_model_id,
                    taxonomy_id=taxonomy_id,
                    max_n=part.max_n,
                    taxonomy_count=part.taxonomy_count,
                    avg_confidence=part.confidence_sum / part.taxonomy_count,
                    image_count=part.image_count,
                )
                for part in merge_into_events(key_parts)
            ]
            session.add_all(events)  # write to event table
            # write to daily_analysis_result table
            session.add(_summary(analysis_day.id, det_model_id, taxonomy_id, events))

    def _images_to_aggregate(
        self,
        session: Session,
        start: datetime,
        end: datetime,
        camera_id: int | None,
        recompute: bool,
    ) -> list[ImageCapture]:
        """Return the images of a day (of camera_id, if given) with their results and
        corrections: all of them for a recompute, else the ones not aggregated yet."""

        statement = (
            select(ImageCapture)
            .where(ImageCapture.captured_at >= start, ImageCapture.captured_at < end)
            .options(
                selectinload(ImageCapture.object_detections).selectinload(
                    ObjectDetection.detection_corrections
                ),
                selectinload(ImageCapture.object_detections).selectinload(
                    ObjectDetection.classification_corrections
                ),
                selectinload(ImageCapture.object_detections)
                .selectinload(ObjectDetection.species_classifications)
                .selectinload(SpeciesClassification.classification_corrections),
                selectinload(ImageCapture.detection_corrections).selectinload(
                    DetectionCorrection.classification_corrections
                ),
            )
            # reload rows already in the session, e.g. a correction just flushed
            .execution_options(populate_existing=True)
        )
        if camera_id is not None:
            statement = statement.where(ImageCapture.camera_id == camera_id)
        if not recompute:
            statement = statement.where(ImageCapture.analyzed_at.is_(None))
        return list(session.scalars(statement).all())

    def _analyzed_image_counts(
        self, session: Session, start: datetime, end: datetime, camera_id: int | None
    ) -> dict[int, int]:
        """Return the number of analyzed images of a day per camera (of camera_id,
        if given)."""
        statement = (
            select(ImageCapture.camera_id, func.count())
            .where(
                ImageCapture.captured_at >= start,
                ImageCapture.captured_at < end,
                ImageCapture.analyzed_at.is_not(None),
            )
            .group_by(ImageCapture.camera_id)
        )
        if camera_id is not None:
            statement = statement.where(ImageCapture.camera_id == camera_id)
        return dict(session.execute(statement).all())

    def pending_days(
        self, session: Session, before: date, tz: str | ZoneInfo | None = None
    ) -> list[date]:
        """Return the days before `before` (in tz, defaults to ANALYSIS_TZ)
        that have images not aggregated yet, oldest first."""

        zone = _zone(tz)
        start, _ = day_bounds(before, zone)
        local_day = _sql_day_of(ImageCapture.captured_at, zone)
        statement = (
            select(local_day)
            .where(
                ImageCapture.analyzed_at.is_(None),
                ImageCapture.captured_at < start,
            )
            .distinct()
            .order_by(local_day)
        )
        return list(session.scalars(statement).all())

    def recompute_for_image(
        self,
        session: Session,
        image_capture_id: int,
        tz: str | ZoneInfo | None = None,
    ) -> None:
        """Rebuild the results of the camera and day of an image, e.g. after a user
        corrected it. The day is taken in tz (defaults to ANALYSIS_TZ).

        Does nothing if the image was not aggregated yet: the next daily aggregation
        will include it. The rebuild uses the thresholds stored on the analysis day,
        not the current ones, so the correction is the only thing that changes the
        results. Does not commit."""

        image = session.get(ImageCapture, image_capture_id)
        if image is None:
            return

        zone = _zone(tz)
        day = day_of(image.captured_at, zone)
        # wait for a running aggregation of the day, then check if it used the image
        _lock_day(session, day)
        session.refresh(image)
        if image.analyzed_at is not None:
            self.compute_daily_results(
                session,
                day,
                zone,
                camera_id=image.camera_id,
                recompute=True,
                keep_thresholds=True,
                commit=False,
            )

    def recompute_all(
        self,
        session: Session,
        before: date,
        tz: str | ZoneInfo | None = None,
        *,
        det_threshold: float | None = None,
        clas_threshold: float | None = None,
    ) -> RecomputeAllResult:
        """Rebuild the results of the days before `before` (in tz, defaults to
        ANALYSIS_TZ) per camera, e.g. after the thresholds changed. Each camera and day
        is committed on its own, so a failure keeps the ones rebuilt so far.

        Images moved out of the watch folder are included. Skipped are a camera and day
        with deleted images, since their results would be lost. They keep their events,
        with their thresholds. Thresholds default like in
        compute_daily_results.
        """

        # the same thresholds for all, and refuse invalid ones before changing anything
        det_threshold, clas_threshold = _resolve_thresholds(
            det_threshold, clas_threshold
        )
        zone = _zone(tz)
        start, _ = day_bounds(before, zone)

        local_day = _sql_day_of(ImageCapture.captured_at, zone)
        with_images = {
            (day, camera_id)
            for day, camera_id in session.execute(
                select(local_day, ImageCapture.camera_id)
                .where(ImageCapture.captured_at < start)
                .distinct()
            )
        }
        analyzed = {
            (day, camera_id)
            for day, camera_id in session.execute(
                select(
                    _sql_day_of(AnalysisDay.start_time, zone),
                    AnalysisDay.camera_id,
                ).where(AnalysisDay.start_time < start)
            )
        }

        # analysis days without any image left can't be rebuilt either
        skipped = analyzed - with_images
        recomputed = []
        for day, camera_id in sorted(with_images):
            try:
                self.compute_daily_results(
                    session,
                    day,
                    zone,
                    camera_id=camera_id,
                    recompute=True,
                    # replace the stored thresholds with the ones of this run
                    keep_thresholds=False,
                    det_threshold=det_threshold,
                    clas_threshold=clas_threshold,
                )
            except DeletedImagesError:
                skipped.add((day, camera_id))
            else:
                recomputed.append((day, camera_id))
        return RecomputeAllResult(recomputed, sorted(skipped))

    def commit_with_recompute(
        self, session: Session, image_capture_id: int | None
    ) -> str | None:
        """Commit pending changes (e.g. a correction) together with the rebuilt
        results of the image's camera and day. Roll back both on error.

        If the results can't be rebuilt since some images were deleted, the changes are
        committed anyway. Returns a warning message for the user in that case,
        otherwise None."""

        message = None
        try:
            session.flush()
            if image_capture_id is not None:
                try:
                    self.recompute_for_image(session, image_capture_id)
                except DeletedImagesError as error:
                    message = (
                        "Your correction is saved, but the daily analysis of "
                        f"{error.day} for camera {error.camera_id} can't be updated, "
                        "because some of its images were deleted."
                    )
            session.commit()
        except Exception:
            session.rollback()
            raise
        return message


# create an instance of the DailyAnalysisResultCRUD class to be used in other modules
daily_analysis_result_crud = DailyAnalysisResultCRUD()
