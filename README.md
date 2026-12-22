[![pre-commit.ci status](https://results.pre-commit.ci/badge/github/ssciwr/sentinel-rat-dashboard/main.svg)](https://results.pre-commit.ci/latest/github/ssciwr/sentinel-rat-dashboard/main)

# Sentinel Rat Dashboard

Work in progress...

## Overview

R Shiny application for browsing animal detection results from PostgreSQL (PostGIS).

The data is rendered for all visitors. Created user accounts can log in from the settings menu
with an account created manually by the CLI on the server. There is no other way to sign up (like in the application).

When logged in, as a user you can update or edit cameras.

The map will render analysis data if any exists. If not, for example in the case of a fresh DB, it says "No data available yet".
(see https://github.com/ssciwr/sentinel-rat-dashboard/pull/24#pullrequestreview-6264497422 for more info)

### Create a user
By running this in the CLI (From the R docker image)

```bash
Rscript src/dashboard/create_user.R Rat12
```

### Create a user
By running this in the CLI (From the R docker image)

```bash
Rscript src/dashboard/create_user.R Rat12
```

## Database

### Data Model

There are 18 tables in the database, which are defined in `src/dashboard/db/data_model.py`. The data model is illustrated in the following figure (will be updated later):

![db-model](docs/figures/sentinel-rat-data-model.png)

#### Predator or prey

Whether a detected animal is a predator or prey is a property of its species, stored in `taxonomy.is_predator`: `true` for predators, `false` for prey, and `NULL` while the species has not been assessed (the default for species added by the `sentinel-rat-pipeline`). A detection gets its role through its most confident species classification; the dashboard shows it in the `role` column (`predator`, `prey`, `not assessed`, or empty for detections without a species classification).

### Folder structure

```
src/dashboard/db/
├── database.py # set up the database connection and session
├── data_model.py # define the SQLAlchemy data model
├── crud.py # define the CRUD operations for the data model
├── utils.py # utility functions
├── <table_name>.py # define the CRUD operations for each table
```

CRUD operations are defined in general in `crud.py` and then specialized for each table in `<table_name>.py`, if needed.

**Note**:

* `camera.py` covers both `Camera` and `CameraLocationHistory` tables
* `detection.py` covers both `ObjectDetection` and `DetectionCorrection` tables
* `classification.py` covers both `SpeciesClassification` and `ClassificationCorrection` tables
* `image.py`: `image_path` is the original path in the watch folder and never changes. When an image is moved out of the watch folder, `mark_image_as_moved` can record where it is kept on the server in `stored_path`, so the image can still be displayed.
* `analysis_result.py` contains the CRUD operations for the `DailyAnalysisResult` table, and the daily analysis that fills it together with the `AnalysisDay` and `Event` tables (see [Daily analysis](#daily-analysis)). Data in these tables can be used to generate reports for other intervals, e.g. weekly, monthly, or yearly.
* `env_data.py` covers both `EnvVariable` and `EnvData` tables, and `habitat.py` covers the `Field`, `HabitatEventType` and `HabitatEvent` tables (see [Environmental and habitat data](#environmental-and-habitat-data)).

Methods implemented in the CRUD classes are summarized in the following table:

* ✓ : implemented or overridden in the specialized CRUD class
* x : not allowed to use directly (raise `NotImplementedError`)
* . : inherited from `CRUDBase` and not overridden in the specialized CRUD class

| Class | add | select | get | filter | update | delete | other methods |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CRUDBase | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |
| CameraCRUD | ✓ | . | . | . | ✓ | . | `save_coordinates`,<br> `select_map_rows` |
| CameraLocationHistoryCRUD | x | . | . | . | x | x | `add_location_change`,<br> `get_by_camera`,<br> `update_valid_to_most_recent_history`,<br> `delete_old_camera_history` |
| ImageCRUD | ✓ | . | . | . | x | . | `get_images_to_move`,<br> `get_images_by_file_status`,<br> `get_images_in_period`,<br> `mark_image_as_analyzed`,<br> `mark_image_as_moved`,<br> `mark_image_as_missing`,<br> `mark_image_as_restored` |
| MLModelCRUD | . | . | . | . | . | . |  |
| ObjectDetectionCRUD | ✓ | . | . | . | x | . | `top_classification` |
| TaxonomyCRUD | . | . | . | . | . | . | `labels`,<br> `get_by_label` |
| SpeciesClassificationCRUD | ✓ | . | . | . | x | . |  |
| AppUserCRUD | ✓ | . | . | . | ✓ | . | `get_login`, `set_password` |
| DetectionCorrectionCRUD | ✓ | . | . | . | ✓ | ✓ |  |
| ClassificationCorrectionCRUD | ✓ | . | . | . | ✓ | ✓ |  |
| DailyAnalysisResultCRUD | . | ✓ | . | . | . | . | `compute_daily_results`,<br> `get_by_start`,<br> `pending_days`,<br> `recompute_for_image`,<br> `recompute_all`,<br> `commit_with_recompute` |
| AnalysisDayCRUD | . | . | . | . | . | . | `get_by_start`,<br> `clear_results` |
| EventCRUD | . | . | . | . | . | . | `get_by_analysis_day` |
| EnvVariableCRUD | . | . | . | . | . | . |  |
| EnvDataCRUD | . | . | . | . | . | . | `add_from_csv`,<br> `get_camera_env_data` |
| FieldCRUD | . | . | . | . | . | . |  |
| HabitatEventTypeCRUD | . | . | . | . | . | . |  |
| HabitatEventCRUD | . | . | . | . | . | . | `get_camera_habitat_events` |



### Daily analysis

`daily_analysis_result_crud.compute_daily_results(session, day)` groups the detections of the images captured on a day (from `ANALYSIS_TIME` on that date to `ANALYSIS_TIME` on the next date in `ANALYSIS_TZ`; defaults `12:00` and `Europe/Berlin`, so that a whole night falls into one day) into **events**, and writes three tables:

| Table | One row per | Contains |
| --- | --- | --- |
| `analysis_day` | camera and day that has been analyzed | `start_time` of the day, the thresholds used (`det_threshold`, `clas_threshold`), and the number of analyzed images (`image_count`), including those without results |
| `event` | event of a species, seen by one detection model | `start_time`, `end_time` and `duration`, `image_count`, `taxonomy_count`, `max_n` (MaxN) and `avg_confidence` |
| `daily_analysis_result` | analysis day, detection model and species with events | `event_count`, `total_event_duration`, the most active event (longest `duration`) and the most busy event (highest `max_n`) |

`event` and `daily_analysis_result` point to their `analysis_day` (`analysis_day_id`), which holds their camera, start of the day and thresholds. The events of a `daily_analysis_result` row are the events of the same analysis day, detection model and species (`result.events` or `event.daily_analysis_result` while using ORM). Deleting an analysis day, or its camera, deletes its events and results.

* **A day with no species event**: A camera and day with an `analysis_day` row but no `daily_analysis_result` row for a species had no events of it; 
* **Not analyzed day**: A day without an `analysis_day` row has not been analyzed yet.

`ANALYSIS_TIME` is a local time like `12:00`; an invalid value raises `ValueError` on import, and it must match the value of the scheduler. The analysis runs every day at `ANALYSIS_TIME`, over the day that just ended, from the scheduler in [sentinel-rat-pipeline](https://github.com/ssciwr/sentinel-rat-pipeline). Only new images are used (`analyzed_at` is `NULL`), and late images are merged into the stored events. 

**Main function**: `compute_daily_results`, returning the `daily_analysis_result` rows of the day.

**Which day a run covers.** A day is named after the date it **starts** on, and each run aggregates the day that has just ended. With the defaults (`ANALYSIS_TIME=12:00`, `ANALYSIS_TZ=Europe/Berlin`):

| Run at | Aggregates day | Images captured from | to (excluded) |
|---|---|---|---|
| 2026-12-10 12:00 | `2026-12-09` | 2026-12-09 12:00 | 2026-12-10 12:00 |
| 2026-12-11 12:00 | `2026-12-10` | 2026-12-10 12:00 | 2026-12-11 12:00 |

So day `2026-12-10` is the night from Dec 10 into Dec 11, and its results appear after the run at noon on Dec 11, **not** on Dec 10. For example:

* images captured at 2026-12-10 20:00, 2026-12-11 03:00 and 2026-12-11 11:59 all belong to day `2026-12-10` (the same night);
* an image captured at 2026-12-11 12:00 belongs to day `2026-12-11`, aggregated at noon on Dec 12;
* `--date 2026-12-10` and `compute_daily_results(session, date(2026, 12, 10))` rebuild that night;
* its rows in `analysis_day` have `start_time` 2026-12-10 12:00+01:00 (11:00 UTC); the day ends at the start of the next one.
* a day is 24 hours, except when the clocks change in Germany: the day the clocks go forward (e.g. `2026-03-28`, noon on Mar 28 to noon on Mar 29) is 23 hours, and the day they go back (e.g. `2026-10-24`) is 25 hours, so that every day still runs from noon to noon in local time.

**Detections**

* Each detection counts once, for its most confident classification. A detection without a species is skipped.
* User corrections override model results, and the latest one wins. Removed detections are skipped, and added ones count.
* `avg_confidence` averages the winning classifications of the detections in an event; a species set by a user counts as `1.0`.
* Each detection model has its own events and results. They must not be summed, as the same animal is counted once per model.

**Events**

* An event is a run of images of one camera with detections of one species (by one detection model), where no two images in a row are more than `EVENT_GAP` apart. The gap is measured between images with that species only: images of other species, or without results, neither join nor split its events.
* `EVENT_GAP_SECONDS` sets `EVENT_GAP` (default `1800`, 30 minutes). An image exactly `EVENT_GAP` after the one before still belongs to the same event.
* `duration` is `end_time - start_time`, the capture times of the first and the last image. If they are equal, e.g. for an event of one image, it is `SINGLE_IMAGE_EVENT_LENGTH`, set by `SINGLE_IMAGE_EVENT_LENGTH_SECONDS` (default `30`).
* `max_n` (MaxN) is the highest number of a species in a single image of the event, so that an animal seen in several images (*mostlikely*) counts once.
* Events are cut at the end of the day: an event running past `ANALYSIS_TIME` ends there, and its images after `ANALYSIS_TIME` start an event of the next day.
* Ties of the most active and the most busy event of a `daily_analysis_result` row go to the earliest event.
* Both settings are read on import, and must be numbers of seconds, `0` or more; anything else raises `ValueError`. Events already stored keep the settings they were built with: to apply new ones, call `recompute_all` (see below).

**Thresholds**

* `DET_CONF_THRESHOLD` and `CLAS_CONF_THRESHOLD` (`0` to `1`, default `0`, which keeps everything) apply to all models. Results below them are left out, and results at them are kept.
* A species set by a user always counts. A detection confirmed by a user skips the detection threshold, but its classifications must still meet theirs.
* Each analysis day stores the thresholds it used (`det_threshold`, `clas_threshold`), also when all of its results were filtered out. Late images use the thresholds of their camera's analysis day.

**Late images**

Images of a day that arrive after it was aggregated are used by the next run. They are merged into the stored events of their camera, detection model and species, which gives the same events as rebuilding the day from all of its images: a late image can extend an event, join two events into one, or start a new event. `taxonomy_count` is stored so that `avg_confidence` stays exact.

**Recomputing**

* `recompute=True` rebuilds a day from all its images, including moved ones, with the current thresholds.
* To apply new thresholds or event settings, call `recompute_all(session, before)`. It rebuilds every camera and day before `before`, and returns the `recomputed` and `skipped` ones.
* A correction of an analyzed image rebuilds its camera and day with the stored thresholds, in the same transaction, so a correction can also split or join events. If images were deleted, the correction is saved with a warning (see below). If the rebuild fails for any other reason, e.g. an invalid threshold, the correction is not saved either.
* Aggregations of the same day wait for each other (PostgreSQL advisory lock).

**Deleted images**

Deleting an image also deletes its results, so they can't be counted again. Each analysis day stores the number of analyzed images of its camera and day (`image_count`), and a rebuild with fewer images left raises `DeletedImagesError`, which protects the stored events. On such a camera and day:

* The analysis day keeps its events, results and thresholds, and late images are still merged into the events.
* `recompute_all` skips it.
* A correction is saved without updating the events, and returns a message for the user in `daily_analysis_warning`.

**Existing databases**

`init_db.py` creates missing tables, but does not change existing ones. If data model is changed, drop the updated tables (or the whole database), run `init_db.py`, and rebuild the results of all days with `recompute_all` (`--recompute-all` in sentinel-rat-pipeline).

### Environmental and habitat data

Environmental data (e.g. temperature, humidity, precipitation) comes from sensors connected to the cameras, and habitat data records what happens on the fields the cameras watch (e.g. cultivation, harvesting):

| Table | One row per | Contains |
| --- | --- | --- |
| `env_variable` | daily statistic of an environmental variable, e.g. the max of temperature | `name` (e.g. `temperature`), `daily_stat` (`mean`, `min`, `max` or `total`), `unit` and `description`; `name` and `daily_stat` together are unique |
| `env_data` | camera, variable statistic and analysis day with readings | `start_time` of the day, the daily `value` and the number of readings it was aggregated from (`reading_count`) |
| `field` | field in the study area | a unique `name`, its `boundary` (a polygon, in the same coordinates as `camera.location`) and `description` |
| `habitat_event_type` | type of habitat event, e.g. harvesting | a unique `name` and `description` |
| `habitat_event` | habitat event on a field | `field_id`, `event_type_id`, `start_time` and `end_time` (after `start_time`) |

Each statistic of a variable is a row of `env_variable`, so a new variable or statistic needs no new column. Deleting a camera or a variable deletes its `env_data` rows, and deleting a field or an event type deletes its habitat events.

**Importing environmental data**

`env_data_crud.add_from_csv(session, csv_path=...)` imports a CSV file of one camera, and returns the number of `env_data` rows added or updated:

* The camera is the one named after the folder of the file, e.g. `CAM01/2026-12.csv` is the data of camera `CAM01`.
* The file has a `time` column (`time_column`) and one column per variable, e.g. `temperature`, `humidity`, `precipitation`; `column_mapping` maps the name of a variable in `env_variable` to its column, if they differ. Columns of other variables are ignored.
* Times are ISO 8601, e.g. `20261214T190731Z`; a time without a timezone is taken in `tz` (default `ANALYSIS_TZ`), which is the timezone where the camera is placed.
* There is one reading every 10 minutes. Empty values, `NA` and `NaN` are no readings.
* The readings are grouped into the same days as the [daily analysis](#daily-analysis) (from `ANALYSIS_TIME` to `ANALYSIS_TIME` in `tz`), so the `start_time` of an `env_data` row is the `start_time` of the `analysis_day` row of the same camera and day. A full day has about 144 readings, and the days the clocks change have 138 or 150.
* For each variable and day, one `env_data` row is written per statistic of the variable in `env_variable`, e.g. the mean, min and max of temperature.
* Importing a file again replaces its days, which are aggregated from that file only: each file should hold whole days.
* A file with an unknown camera, without a time column, or with an invalid time or value raises `ValueError` (with its line), and nothing is imported.

`env_data_crud.get_camera_env_data(session, camera_id=..., start_time=..., end_time=..., tz=None)` returns the `env_data` rows of a camera, with their `env_variable`, for the days that start within the period, from the day that `start_time` falls into.

**Habitat events of a camera**

There is no foreign key between cameras and fields: a camera watches the field whose `boundary` covers its current location, including its edge (`ST_Covers`), so moving a camera needs no update of the habitat data. `habitat_event_crud.get_camera_habitat_events(session, camera_id=..., start_time=..., end_time=..., tz=None)` returns the habitat events of the field of a camera that overlap a period, with their `field` and `event_type`, ordered by `start_time`.

In both functions, a `start_time` or `end_time` without a timezone is taken in `tz` (default `ANALYSIS_TZ`), and `end_time` must not be before `start_time`.

## Dashboard

The dashboard uses the analysis timezone and reads predator/prey roles from `taxonomy.is_predator`

Images are read from the folder in `WATCH_FOLDER_DOCKER` (default `/data/images`), which is the watch folder of `sentinel-rat-pipeline`, since `image_path` is stored relative to it. It must be mounted there and readable for the dashboard.

To support future interoperability should that be needed/should multiple versions of models be present in the database, the `DASHBOARD_DET_MODEL_ID` parameter can be set to control to the model ID to display.

To prevent incorrect System State in the UI, only data from one single model is ever used.

## Development

Currently, we are using:

* Python 3.13
* R 4.4

### Install dependencies

For Python depencencies, run the following command:
```bash
pip install -e .[dev]
```

For R dependencies, make sure you have R and its dependencies installed:
```bash
sudo apt update
sudo apt install r-base
sudo apt-get install -y \
            libpng-dev \
            libpq-dev \
            libssl-dev \
            libuv1-dev \
            libcurl4-openssl-dev \
            libxml2-dev \
            libgit2-dev \
            python3-dev \
            python3-pip
```

Create a folder to install R packages, if needed:
```bash
mkdir -p ~/R/library
export R_LIBS_USER=~/R/library
```

Then, install R packages:
```bash
Rscript install.R
```

### Testing

For Python tests, the PostgreSQL database is handled by `testcontainers`'s `PostgresContainer` as configured in `tests/conftest.py`. To run the tests, use the following command:
```bash
pytest tests/
```

To run R tests, we first need to set up the database. **There might be a simpler way to do this (TBU.)**
```bash
docker run --name sentinel-postgres \
  -e POSTGRES_DB=sentinel_db \
  -e POSTGRES_USER=sentinel_user \
  -e POSTGRES_PASSWORD=sentinel_pass \
  -p 5432:5432 \
  -d postgis/postgis:17-3.5
```

Check if the database is ready:
```bash
docker exec sentinel-postgres pg_isready -U sentinel_user -d sentinel_db
```

You should see the following output (on Linux):
```
/var/run/postgresql:5432 - accepting connections
```

Then set the environment variables for the database connection:
```bash
export POSTGRES_HOST=localhost
export POSTGRES_PORT=5432
export POSTGRES_DB=sentinel_db
export POSTGRES_USER=sentinel_user
export POSTGRES_PASSWORD=sentinel_pass
```

Initialize the database schema:
```bash
python src/dashboard/init_db.py
```


Finally, run the R tests:
```bash
Rscript -e 'source("src/dashboard/R/db.R"); library(testthat); test_dir("tests/testthat")'
```

Stop and remove the database container when done:
```bash
docker stop sentinel-postgres
docker rm sentinel-postgres
```
