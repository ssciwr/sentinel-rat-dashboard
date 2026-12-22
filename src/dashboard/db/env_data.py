"""CRUD helpers for the env_variable and env_data tables"""

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from pandas.errors import EmptyDataError
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, contains_eager

from sqlalchemy.orm import Session

from dashboard.db.crud import CRUDBase

from . import utils
from .analysis_result import _zone, day_bounds, day_of
from .data_model import Camera, EnvData, EnvVariable

# the CSV column of each variable in the env_variable table, if none is given
DEFAULT_COLUMN_MAPPING = {
    "temperature": "temperature",
    "humidity": "humidity",
    "precipitation": "precipitation",
}

# CSV values that mean the sensor gave no reading, compared in lower case
MISSING_VALUES = {"", "na", "n/a", "nan", "null", "none"}

# the pandas aggregation of the readings of a day, for each daily_stat of
# env_variable
DAILY_STATS = {
    "mean": "mean",
    "min": "min",
    "max": "max",
    "total": "sum",
}


def parse_csv_time(value: str, tz: str | ZoneInfo | None = None) -> datetime:
    """Parse a time of the CSV, like 20261214T190731Z (UTC) or 2026-12-14T19:07:31.
    A time without a timezone is taken in tz, which defaults to ANALYSIS_TZ.
    Raises ValueError if it is not an ISO 8601 time."""

    return utils.with_zone(datetime.fromisoformat(value.strip()), _zone(tz))


def _line(index) -> int:
    """The line in the CSV file of a row of its data frame; line 1 is the header."""

    return int(index) + 2


def _parse_values(values: pd.Series, csv_path: Path) -> pd.Series:
    """Parse a column of the CSV into numbers, NaN where the sensor gave no reading.
    Raises ValueError at the first value that is not a number."""

    values = values.str.strip()
    missing = values.str.lower().isin(MISSING_VALUES)
    numbers = pd.to_numeric(values.mask(missing), errors="coerce")
    invalid = numbers.isna() & ~missing
    if invalid.any():
        index = invalid.idxmax()
        raise ValueError(
            f"{csv_path}, line {_line(index)}: "
            f"{values[index]!r} in column {values.name!r} is not a number"
        )
    return numbers


class EnvVariableCRUD(CRUDBase[EnvVariable]):
    """CRUD helper for the env_variable table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(EnvVariable)


# create instance of EnvVariableCRUD to be used in other modules
env_variable_crud = EnvVariableCRUD()


class EnvDataCRUD(CRUDBase[EnvData]):
    """CRUD helper for the env_data table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(EnvData)

    def add_from_csv(
        self,
        session: Session,
        *,
        csv_path: str | Path,
        time_column: str = "time",
        column_mapping: dict[str, str] | None = None,
        tz: str | ZoneInfo | None = None,
        commit: bool = True,
    ) -> int:
        """Add data into env_data table from a CSV file, and return the number of
        env_data rows added or updated.

        The CSV file contains environmental data for the camera whose name is the
        name of the folder the file is stored in, e.g. CAM01/2026-12.csv, with one
        reading every 10 minutes and its time in time_column, e.g. 20261214T190731Z.

        The readings are grouped into the analysis days of the daily analysis
        result: a day runs from ANALYSIS_TIME on its date to ANALYSIS_TIME on the
        next date in tz (see day_bounds and day_of in analysis_result.py), so it
        lasts 23, 24 or 25 hours, and its start_time is the start_time of the
        analysis_day row of the same camera and day. Every day in the file is added.

        The readings of each variable on a day are aggregated into one row of the
        env_data table per statistic of the variable in the env_variable table
        (e.g. the mean, min and max of temperature), with the number of readings in
        reading_count.

        Empty values and values like NA or NaN are no readings.
        A variable without statistics in env_variable, or without its column in the
        CSV, is skipped.

        A row that is already in env_data for the camera, statistic and day is
        replaced, so importing a file again updates its days.

        **A day is aggregated from this file only, so each file should hold whole days.**

        column_mapping maps the name of each variable in the env_variable table to
        its column in the CSV, so that the values in the CSV are read properly;
        it defaults to DEFAULT_COLUMN_MAPPING.

        tz is the timezone of the times in the CSV without a timezone, which is the
        timezone where the camera is placed, and the timezone of the analysis days.
        It defaults to ANALYSIS_TZ.

        Raises ValueError if the camera does not exist, or the CSV has no time
        column or an invalid time or value."""

        if column_mapping is None:
            column_mapping = DEFAULT_COLUMN_MAPPING
        zone = _zone(tz)
        csv_path = Path(csv_path)

        camera_name = csv_path.parent.name
        camera_id = session.execute(
            select(Camera.id).where(Camera.name == camera_name)
        ).scalar_one_or_none()
        if camera_id is None:
            raise ValueError(
                f"No camera named {camera_name!r}, the folder of {csv_path.name}."
            )

        # the statistics to compute for each variable in column_mapping
        stats_of: dict[str, list[EnvVariable]] = defaultdict(list)
        for variable in session.execute(
            select(EnvVariable).where(EnvVariable.name.in_(column_mapping))
        ).scalars():
            stats_of[variable.name].append(variable)

        # every value as a string, so that the values and times are parsed here
        try:
            frame = pd.read_csv(
                csv_path, dtype=str, keep_default_na=False, encoding="utf-8-sig"
            ).fillna(
                ""
            )  # short rows
        except EmptyDataError as exc:
            raise ValueError(f"{csv_path} is empty.") from exc
        header = list(frame.columns)
        if time_column not in header:
            raise ValueError(
                f"{csv_path} has no time column {time_column!r}, "
                f"its columns are {header}."
            )
        columns = {
            name: column_mapping[name]
            for name in stats_of
            if column_mapping[name] in header
        }

        # the analysis day of each reading
        days = []
        for index, value in frame[time_column].items():
            try:
                days.append(day_of(parse_csv_time(value, zone), zone))
            except ValueError as exc:
                raise ValueError(f"{csv_path}, line {_line(index)}: {exc}") from exc
        if not columns:
            return 0

        # one column of numbers per variable, NaN where there is no reading
        readings = pd.DataFrame(
            {
                name: _parse_values(frame[column], csv_path)
                for name, column in columns.items()
            },
            index=frame.index,
        )
        # the statistics of each variable and day; count leaves out NaN
        daily = readings.groupby(pd.Series(days, index=frame.index)).agg(
            [*DAILY_STATS.values(), "count"]
        )

        rows = [
            {
                "camera_id": camera_id,
                "env_variable_id": variable.id,
                "start_time": day_bounds(day, zone)[0],
                "value": float(stats[DAILY_STATS[variable.daily_stat]]),
                "reading_count": int(stats["count"]),
            }
            for name in columns
            for day, stats in daily[name].iterrows()
            if stats["count"] > 0
            for variable in stats_of[name]
        ]
        if not rows:
            return 0

        statement = insert(EnvData).values(rows)
        statement = statement.on_conflict_do_update(
            constraint="uq_env_data",
            set_={
                "value": statement.excluded.value,
                "reading_count": statement.excluded.reading_count,
            },
        )
        session.execute(statement)
        if commit:
            utils.commit(session)
        return len(rows)

    def get_camera_env_data(
        self,
        session: Session,
        *,
        camera_id: int,
        start_time: datetime,
        end_time: datetime,
        tz: str | ZoneInfo | None = None,
    ) -> list[EnvData]:
        """Return environmental data of a camera, within a period of time.

        The rows of the days (see day_bounds, in tz, which defaults to ANALYSIS_TZ)
        that start in the period are returned, from the day that start_time falls
        into, with their env_variable loaded. They are ordered by day, then by
        variable name and statistic.

        This period should cover at least one whole day. Otherwise, the data for the day
        of the start time will be returned.

        A start_time or end_time without a timezone is taken in tz.

        Raises ValueError if end_time is before start_time."""

        zone = _zone(tz)
        start_time = utils.with_zone(start_time, zone)
        end_time = utils.with_zone(end_time, zone)
        if end_time < start_time:
            raise ValueError(
                f"end_time {end_time} must not be before start_time {start_time}"
            )
        first_day_start, _ = day_bounds(day_of(start_time, zone), zone)

        statement = (
            select(EnvData)
            .join(EnvData.env_variable)
            .options(contains_eager(EnvData.env_variable))
            .where(
                EnvData.camera_id == camera_id,
                EnvData.start_time >= first_day_start,
                or_(
                    EnvData.start_time < end_time,
                    EnvData.start_time == first_day_start,
                ),
            )
            .order_by(EnvData.start_time, EnvVariable.name, EnvVariable.daily_stat)
        )
        return list(session.execute(statement).scalars().all())


# create instance of EnvDataCRUD to be used in other modules
env_data_crud = EnvDataCRUD()
