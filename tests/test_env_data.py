"""Tests of the env_variable and env_data tables, and of importing and reading
environmental data."""

import csv
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError

from dashboard.db import camera_crud, env_data_crud, env_variable_crud
from dashboard.db.analysis_result import day_bounds
from dashboard.db.env_data import parse_csv_time

# Sri Lanka (UTC+5:30) has no daylight saving time, so every day of the tests has
# 24 hours and the same offset, whatever date they use
TZ = "Asia/Colombo"
# a timezone with daylight saving time, for the days that have 23 or 25 hours
DST_TZ = "Europe/Berlin"
DAY = date(2026, 12, 14)


def day_start(day: date, tz: str = TZ) -> datetime:
    return day_bounds(day, tz)[0]


@pytest.fixture
def camera(get_session):
    return camera_crud.add(get_session, name="CAM01", location=(8.67, 49.41))


@pytest.fixture
def variables(get_session):
    """The statistics of temperature, humidity and precipitation, by (name, stat)."""

    stats = [
        ("temperature", "mean", "°C"),
        ("temperature", "min", "°C"),
        ("temperature", "max", "°C"),
        ("humidity", "mean", "%"),
        ("precipitation", "total", "mm"),
    ]
    return {
        (name, stat): env_variable_crud.add(
            get_session, name=name, daily_stat=stat, unit=unit
        )
        for name, stat, unit in stats
    }


@pytest.fixture
def write_csv(tmp_path):
    """Write a CSV into a folder named after the camera, and return its path."""

    def _write_csv(rows, camera_name="CAM01", file_name="data.csv"):
        folder = tmp_path / camera_name
        folder.mkdir(exist_ok=True)
        path = folder / file_name
        with path.open("w", newline="") as file:
            csv.writer(file).writerows(rows)
        return path

    return _write_csv


def stored(session):
    """The env_data rows as {(start_time, name, stat): (value, reading_count)}."""

    return {
        (row.start_time, row.env_variable.name, row.env_variable.daily_stat): (
            row.value,
            row.reading_count,
        )
        for row in env_data_crud.select(session)
    }


HEADER = ["time", "temperature", "humidity", "precipitation"]


# --- env_variable and env_data tables ---


def test_a_variable_has_one_row_per_statistic(get_session, variables):
    with pytest.raises(IntegrityError, match="uq_env_variable"):
        env_variable_crud.add(
            get_session, name="temperature", daily_stat="mean", unit="°C"
        )
    get_session.rollback()


def test_a_variable_refuses_unknown_statistics(get_session):
    with pytest.raises(DataError, match="invalid input value for enum env_daily_stat"):
        env_variable_crud.add(
            get_session, name="temperature", daily_stat="median", unit="°C"
        )
    get_session.rollback()


def test_env_data_is_unique_per_camera_statistic_and_day(
    get_session, camera, variables
):
    data = {
        "camera_id": camera.id,
        "env_variable_id": variables["temperature", "mean"].id,
        "start_time": day_start(DAY),
        "value": 3.0,
        "reading_count": 144,
    }
    env_data_crud.add(get_session, **data)

    duplicate = data | {"value": 4.0}

    with pytest.raises(IntegrityError, match="uq_env_data"):
        env_data_crud.add(get_session, **duplicate)
    get_session.rollback()


def test_env_data_needs_readings(get_session, camera, variables):
    data = {
        "camera_id": camera.id,
        "env_variable_id": variables["temperature", "mean"].id,
        "start_time": day_start(DAY),
        "value": 3.0,
        "reading_count": 0,
    }

    with pytest.raises(IntegrityError, match="ck_env_data_reading_count"):
        env_data_crud.add(get_session, **data)
    get_session.rollback()


@pytest.fixture
def imported(get_session, camera, variables, write_csv):
    """Import one reading of every variable on DAY."""

    path = write_csv([HEADER, ["20261214T190731Z", "5", "80", "1"]])
    env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)


def test_deleting_a_camera_deletes_its_env_data(get_session, camera, imported):
    assert camera_crud.delete(get_session, camera.id)

    assert env_data_crud.select(get_session) == []


def test_deleting_a_variable_deletes_its_env_data(get_session, variables, imported):
    assert env_variable_crud.delete(get_session, variables["humidity", "mean"].id)

    assert {name for _, name, _ in stored(get_session)} == {
        "temperature",
        "precipitation",
    }


def test_deleting_a_variable_in_sql_deletes_its_env_data(get_session, imported):
    get_session.execute(text("DELETE FROM env_variable WHERE name = 'temperature'"))
    get_session.commit()

    assert {name for _, name, _ in stored(get_session)} == {
        "humidity",
        "precipitation",
    }


# --- parse_csv_time ---


def test_a_csv_time_in_utc_keeps_its_timezone():
    assert parse_csv_time("20261214T190731Z", TZ) == datetime(
        2026, 12, 14, 19, 7, 31, tzinfo=UTC
    )


def test_a_csv_time_without_timezone_is_taken_in_tz():
    assert parse_csv_time("20261214T190731", TZ) == datetime(
        2026, 12, 14, 13, 37, 31, tzinfo=UTC
    )
    assert parse_csv_time("20261214T190731", "UTC") == datetime(
        2026, 12, 14, 19, 7, 31, tzinfo=UTC
    )


def test_a_csv_time_must_be_iso_8601():
    with pytest.raises(ValueError):
        parse_csv_time("14.12.2026 19:07", TZ)


# --- add_from_csv ---


def test_readings_are_aggregated_per_analysis_day(
    get_session, camera, variables, write_csv
):
    first, second = day_start(DAY), day_start(DAY + timedelta(days=1))
    path = write_csv(
        [
            HEADER,
            # first day: from its start to just before the second day starts
            [f"{first:%Y%m%dT%H%M%S%z}", "10", "80", "0.5"],
            [f"{first + timedelta(hours=8):%Y%m%dT%H%M%S%z}", "20", "90", "1.0"],
            [f"{second - timedelta(minutes=10):%Y%m%dT%H%M%S%z}", "0", "", "0.25"],
            # second day
            [f"{second:%Y%m%dT%H%M%S%z}", "5", "70", "0"],
        ]
    )

    assert env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ) == 10

    assert stored(get_session) == {
        (first, "temperature", "mean"): (10.0, 3),
        (first, "temperature", "min"): (0.0, 3),
        (first, "temperature", "max"): (20.0, 3),
        # the empty humidity is no reading
        (first, "humidity", "mean"): (85.0, 2),
        (first, "precipitation", "total"): (1.75, 3),
        (second, "temperature", "mean"): (5.0, 1),
        (second, "temperature", "min"): (5.0, 1),
        (second, "temperature", "max"): (5.0, 1),
        (second, "humidity", "mean"): (70.0, 1),
        (second, "precipitation", "total"): (0.0, 1),
    }


def test_the_days_match_the_analysis_days_of_the_camera(
    get_session, camera, variables, write_csv
):
    path = write_csv([HEADER, ["20261214T190731Z", "5", "80", "1"]])

    env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)

    (start_time,) = {row.start_time for row in env_data_crud.select(get_session)}
    assert start_time == day_start(DAY)


def test_a_day_at_the_end_of_daylight_saving_time_has_25_hours(
    get_session, camera, variables, write_csv
):
    # clocks go back in Berlin in the night of 2026-10-25; step in UTC, since
    # arithmetic in a ZoneInfo timezone steps in wall time and skips the extra hour
    start, end = (
        moment.astimezone(UTC) for moment in day_bounds(date(2026, 10, 24), DST_TZ)
    )
    times = []
    while start + timedelta(minutes=10 * len(times)) < end:
        times.append(start + timedelta(minutes=10 * len(times)))
    path = write_csv(
        [HEADER] + [[f"{t:%Y%m%dT%H%M%SZ}", "1", "50", "0"] for t in times]
    )

    env_data_crud.add_from_csv(get_session, csv_path=path, tz=DST_TZ)

    counts = {count for _, count in stored(get_session).values()}
    assert counts == {150}


def test_times_without_timezone_are_taken_in_tz(
    get_session, camera, variables, write_csv
):
    # 12:30 in UTC is after the start of DAY; taken in TZ (UTC+5:30), it would be
    # 07:00 in UTC, before it
    path = write_csv([HEADER, ["20261214T123000", "5", "80", "1"]])

    env_data_crud.add_from_csv(get_session, csv_path=path, tz="UTC")

    (start_time,) = {row.start_time for row in env_data_crud.select(get_session)}
    assert start_time == day_start(DAY, "UTC")


def test_importing_a_file_again_replaces_its_days(
    get_session, camera, variables, write_csv
):
    path = write_csv([HEADER, ["20261214T190731Z", "5", "80", "1"]])
    env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)

    path = write_csv(
        [
            HEADER,
            ["20261214T190731Z", "5", "80", "1"],
            ["20261214T191731Z", "7", "90", "2"],
        ]
    )
    env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)

    data = stored(get_session)
    assert len(data) == 5
    assert data[day_start(DAY), "temperature", "mean"] == (6.0, 2)
    assert data[day_start(DAY), "precipitation", "total"] == (3.0, 2)


def test_variables_without_a_column_or_statistics_are_skipped(
    get_session, camera, variables, write_csv
):
    path = write_csv([["time", "temperature", "wind"], ["20261214T190731Z", "5", "3"]])

    assert env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ) == 3

    assert {name for _, name, _ in stored(get_session)} == {"temperature"}


def test_column_mapping_maps_variables_to_csv_columns(
    get_session, camera, variables, write_csv
):
    path = write_csv([["time", "temp_c"], ["20261214T190731Z", "5"]])

    env_data_crud.add_from_csv(
        get_session,
        csv_path=path,
        column_mapping={"temperature": "temp_c"},
        tz=TZ,
    )

    assert stored(get_session)[day_start(DAY), "temperature", "mean"] == (5.0, 1)


def test_values_like_na_are_no_readings(get_session, camera, variables, write_csv):
    path = write_csv(
        [
            HEADER,
            ["20261214T190731Z", "NA", "NaN", "1"],
            ["20261214T191731Z", "4", "", "1"],
        ]
    )

    env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)

    data = stored(get_session)
    assert data[day_start(DAY), "temperature", "mean"] == (4.0, 1)
    assert (day_start(DAY), "humidity", "mean") not in data


def test_a_file_without_readings_adds_nothing(
    get_session, camera, variables, write_csv
):
    path = write_csv([HEADER])

    assert env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ) == 0
    assert env_data_crud.select(get_session) == []


def test_a_file_without_variable_columns_adds_nothing(
    get_session, camera, variables, write_csv
):
    path = write_csv([["time"], ["20261214T190731Z"]])

    assert env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ) == 0
    assert env_data_crud.select(get_session) == []


def test_an_empty_file_is_refused(get_session, camera, variables, write_csv):
    path = write_csv([])

    with pytest.raises(ValueError, match="is empty"):
        env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)


def test_a_short_row_has_no_readings_for_its_missing_values(
    get_session, camera, variables, write_csv
):
    path = write_csv([HEADER, ["20261214T190731Z", "5"]])

    env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)

    assert {name for _, name, _ in stored(get_session)} == {"temperature"}


def test_the_camera_is_the_folder_of_the_file(
    get_session, camera, variables, write_csv
):
    path = write_csv([HEADER, ["20261214T190731Z", "5", "80", "1"]], "CAM02")

    with pytest.raises(ValueError, match="No camera named 'CAM02'"):
        env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)


@pytest.mark.parametrize(
    "rows, message",
    [
        ([["date", "temperature"], ["20261214T190731Z", "5"]], "no time column"),
        ([HEADER, ["yesterday", "5", "80", "1"]], "line 2"),
        (
            [
                HEADER,
                ["20261214T190731Z", "5", "80", "1"],
                ["20261214T191731Z", "warm", "80", "1"],
            ],
            "line 3",
        ),
    ],
)
def test_invalid_files_are_refused(
    get_session, camera, variables, write_csv, rows, message
):
    path = write_csv(rows)

    with pytest.raises(ValueError, match=message):
        env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)
    assert env_data_crud.select(get_session) == []


# --- get_camera_env_data ---


@pytest.fixture
def three_days(get_session, camera, variables, write_csv):
    """Temperature of CAM01 on DAY and the two days after, humidity on DAY only,
    and temperature of CAM02 on DAY."""

    rows = [HEADER]
    for offset in range(3):
        moment = day_start(DAY + timedelta(days=offset)) + timedelta(hours=1)
        humidity = "80" if offset == 0 else ""
        rows.append([f"{moment:%Y%m%dT%H%M%S%z}", str(offset), humidity, ""])
    env_data_crud.add_from_csv(get_session, csv_path=write_csv(rows), tz=TZ)

    camera_crud.add(get_session, name="CAM02", location=(8.7, 49.4))
    path = write_csv([HEADER, ["20261214T190731Z", "9", "", ""]], "CAM02")
    env_data_crud.add_from_csv(get_session, csv_path=path, tz=TZ)
    return camera


def summary(rows):
    return [
        (row.start_time, row.env_variable.name, row.env_variable.daily_stat)
        for row in rows
    ]


def test_the_data_of_the_days_in_a_period_are_returned_in_order(
    get_session, three_days
):
    rows = env_data_crud.get_camera_env_data(
        get_session,
        camera_id=three_days.id,
        start_time=day_start(DAY),
        end_time=day_start(DAY + timedelta(days=2)),
        tz=TZ,
    )

    first, second = day_start(DAY), day_start(DAY + timedelta(days=1))
    assert summary(rows) == [
        (first, "humidity", "mean"),
        (first, "temperature", "mean"),
        (first, "temperature", "min"),
        (first, "temperature", "max"),
        (second, "temperature", "mean"),
        (second, "temperature", "min"),
        (second, "temperature", "max"),
    ]
    assert {row.camera_id for row in rows} == {three_days.id}


def test_a_period_starting_within_a_day_includes_that_day(get_session, three_days):
    rows = env_data_crud.get_camera_env_data(
        get_session,
        camera_id=three_days.id,
        start_time=day_start(DAY) + timedelta(hours=3),
        end_time=day_start(DAY + timedelta(days=1)) + timedelta(hours=1),
        tz=TZ,
    )

    assert {start for start, _, _ in summary(rows)} == {
        day_start(DAY),
        day_start(DAY + timedelta(days=1)),
    }


def test_a_period_shorter_than_a_day_returns_the_day_of_its_start(
    get_session, three_days
):
    start = day_start(DAY + timedelta(days=1)) + timedelta(hours=3)

    rows = env_data_crud.get_camera_env_data(
        get_session,
        camera_id=three_days.id,
        start_time=start,
        end_time=start + timedelta(hours=1),
        tz=TZ,
    )

    assert {start for start, _, _ in summary(rows)} == {
        day_start(DAY + timedelta(days=1))
    }


def test_a_period_without_timezone_is_taken_in_tz(get_session, three_days):
    # the start of DAY and of the next day as wall times in TZ
    start = day_start(DAY).replace(tzinfo=None)
    end = day_start(DAY + timedelta(days=1)).replace(tzinfo=None)

    rows = env_data_crud.get_camera_env_data(
        get_session, camera_id=three_days.id, start_time=start, end_time=end, tz=TZ
    )

    assert {start for start, _, _ in summary(rows)} == {day_start(DAY)}


def test_a_period_can_mix_times_with_and_without_timezone(get_session, three_days):
    rows = env_data_crud.get_camera_env_data(
        get_session,
        camera_id=three_days.id,
        start_time=day_start(DAY).replace(tzinfo=None),
        end_time=day_start(DAY + timedelta(days=2)),
        tz=TZ,
    )

    assert {start for start, _, _ in summary(rows)} == {
        day_start(DAY),
        day_start(DAY + timedelta(days=1)),
    }


@pytest.mark.parametrize(
    "start_time, end_time",
    [
        (
            datetime(2026, 12, 15, 12, tzinfo=UTC),
            datetime(2026, 12, 14, 12, tzinfo=UTC),
        ),
        (datetime(2026, 12, 15, 12), datetime(2026, 12, 14, 12)),
    ],
)
def test_a_period_ending_before_it_starts_is_refused(
    get_session, camera, start_time, end_time
):
    camera_id = camera.id

    with pytest.raises(ValueError, match="must not be before"):
        env_data_crud.get_camera_env_data(
            get_session, camera_id=camera_id, start_time=start_time, end_time=end_time
        )
