# tests/conftest.py

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker
from testcontainers.community.postgres import PostgresContainer

from dashboard.db import (
    analysis_day_crud,
    app_user_crud,
    camera_crud,
    classification_correction_crud,
    classification_crud,
    daily_analysis_result_crud,
    detection_correction_crud,
    detection_crud,
    event_crud,
    image_crud,
    ml_model_crud,
    taxonomy_crud,
)
from dashboard.db.data_model import Base, ImageCapture

from .analysis_result.helpers import NEW_BBOX, add_detection, add_image, at, compute

# for local docker desktop,
# environ["DOCKER_HOST"] is "unix:///home/[user]/.docker/desktop/docker.sock"


@pytest.fixture
def point_str():
    return "SRID=4326;POINT({} {})"


@pytest.fixture
def location_text():
    def _location_text(session, table, row_id):
        statement = select(func.ST_AsEWKT(table.location)).where(table.id == row_id)
        return session.execute(statement).scalar_one()

    return _location_text


def _psycopg_url(connection_url):
    return connection_url.replace(
        "postgresql+psycopg2://", "postgresql+psycopg://"
    ).replace("postgresql://", "postgresql+psycopg://")


@pytest.fixture(scope="module")
def get_docker_image():
    return "postgis/postgis:17-3.5"


@pytest.fixture(scope="module")
def get_engine_with_tables(get_docker_image):
    with PostgresContainer(get_docker_image) as postgres:
        engine = create_engine(_psycopg_url(postgres.get_connection_url()))
        Base.metadata.create_all(engine)

        yield engine

        Base.metadata.drop_all(engine)


@pytest.fixture(scope="module")
def get_engine_without_tables(get_docker_image):
    with PostgresContainer(get_docker_image) as postgres:
        engine = create_engine(_psycopg_url(postgres.get_connection_url()))

        yield engine

        Base.metadata.drop_all(engine)


@pytest.fixture
def get_session(get_engine_with_tables):
    connection = get_engine_with_tables.connect()
    session_class = sessionmaker(bind=connection)
    session = session_class()

    yield session

    # tear down
    session.close()
    connection.close()


@pytest.fixture(autouse=True)
def clean_db(get_session):
    yield
    get_session.execute(
        text("""
            TRUNCATE TABLE
                camera_location_history,
                camera,
                image_capture,
                ml_model,
                object_detection,
                taxonomy,
                species_classification,
                app_user,
                detection_correction,
                classification_correction,
                analysis_day,
                daily_analysis_result,
                event
            RESTART IDENTITY CASCADE;
            ALTER SEQUENCE new_detection_id_seq RESTART WITH 1;
            ALTER SEQUENCE new_classification_id_seq RESTART WITH 1;
            """)
    )  # restart identity restart owned sequences, the ALTER commands for manually created sequences
    get_session.commit()


@pytest.fixture
def camera_data():
    return {
        "create": {
            "name": "Camera 1",
            "location": (81.001, 7.001),
            "description": "Main entrance camera",
            "status": "active",
        },
        "create_another": {
            "name": "Camera 2",
            "location": (81.002, 7.002),
            "description": "Backyard camera",
            "status": "inactive",
            "installation_date": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
        },
        "update": {
            "name": "Camera 1 Updated",
            "location": (81.003, 7.003),
            "description": "Updated entrance camera",
            "status": "inactive",
        },
    }


@pytest.fixture
def created_camera(get_session, camera_data):
    def _create_camera():
        return camera_crud.add(get_session, **camera_data["create"])

    return _create_camera


@pytest.fixture
def created_multi_cameras(get_session, camera_data, created_camera):
    def _create_cameras():
        created_camera()
        camera_crud.add(get_session, **camera_data["create_another"])
        return camera_crud.select(get_session)

    return _create_cameras


@pytest.fixture
def image_data():
    return {
        "create": {
            "camera_id": 1,
            "image_path": "/path/to/image.jpg",
            "location": (7.1234, 50.5678),
        },
        "create_another": {
            "camera_id": 1,
            "image_path": "/path/to/image_with_timestamps.jpg",
            "location": (7.1234, 50.5678),
            "captured_at": datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC),
            "uploaded_at": datetime(2024, 1, 1, 12, 5, 0, tzinfo=UTC),
        },
    }


@pytest.fixture
def created_image(get_session, created_camera, image_data):
    def _create_image():
        # image_path is unique, so reuse the image if another fixture created it
        existing = get_session.scalars(
            select(ImageCapture).where(
                ImageCapture.image_path == image_data["create"]["image_path"]
            )
        ).first()
        if existing is not None:
            return existing
        created_camera()  # Ensure a camera exists before creating an image
        return image_crud.add(get_session, **image_data["create"])

    return _create_image


@pytest.fixture
def created_multi_images(get_session, image_data, created_image):
    def _create_images():
        created_image()
        image_crud.add(get_session, **image_data["create_another"])
        return image_crud.select(get_session)

    return _create_images


@pytest.fixture
def ml_model_data():
    return {
        "create": {
            "name": "Model 1",
            "version": "v1.0",
            "task": "detection",
            "description": "First detection model",
        },
        "create_another": {
            "name": "Model 2",
            "task": "classification",
        },
        "update": {
            "name": "Model 1 Updated",
            "version": "v1.1",
            "task": "classification",
            "description": "Updated classification model",
        },
    }


@pytest.fixture
def created_ml_model(get_session, ml_model_data):
    def _create_ml_model():
        return ml_model_crud.add(get_session, **ml_model_data["create"])

    return _create_ml_model


@pytest.fixture
def created_multi_ml_models(get_session, ml_model_data, created_ml_model):
    def _create_ml_models():
        created_ml_model()
        ml_model_crud.add(get_session, **ml_model_data["create_another"])
        return ml_model_crud.select(get_session)

    return _create_ml_models


@pytest.fixture
def object_detection_data():
    return {
        "create": {
            "image_capture_id": 1,
            "det_model_id": 1,
            "confidence": 0.95,
            "bbox": {"x_min": 0.1, "y_min": 0.1, "x_max": 0.15, "y_max": 0.15},
            "detected_class": "animal",
        },
        "create_another": {
            "image_capture_id": 1,
            "det_model_id": 1,
            "confidence": 0.88,
            "bbox": {"x_min": 0.15, "y_min": 0.15, "x_max": 0.21, "y_max": 0.21},
            "detected_class": "vehicle",
        },
        "update": {
            "confidence": 0.98,
            "detected_class": "rodent",
        },
    }


@pytest.fixture
def created_object_detection(
    get_session, object_detection_data, created_image, created_ml_model
):
    def _create_object_detection():
        created_image()  # Ensure an image exists before creating an object detection
        created_ml_model()  # Ensure a model exists before creating an object detection
        return detection_crud.add(get_session, **object_detection_data["create"])

    return _create_object_detection


@pytest.fixture
def created_multi_object_detections(
    get_session, object_detection_data, created_object_detection
):
    def _create_object_detections():
        created_object_detection()
        detection_crud.add(get_session, **object_detection_data["create_another"])
        return detection_crud.select(get_session)

    return _create_object_detections


@pytest.fixture
def taxonomy_data():
    return {
        "create": {
            "species": "Rattus norvegicus",
            "genus": "Rattus",
            "family": "Muridae",
        },
        "create_another": {
            "species": "Mus musculus",
            "genus": "Mus",
            "family": "Muridae",
            "kingdom": "Animalia",
            "phylum": "Chordata",
            "class_name": "Mammalia",
            "order": "Rodentia",
            "common_name": "House mouse",
            "is_predator": False,
        },
        "update": {
            "common_name": "Updated common name",
        },
    }


@pytest.fixture
def created_taxonomy(get_session, taxonomy_data):
    def _create_taxonomy():
        return taxonomy_crud.add(get_session, **taxonomy_data["create"])

    return _create_taxonomy


@pytest.fixture
def created_multi_taxonomies(get_session, taxonomy_data, created_taxonomy):
    def _create_taxonomies():
        created_taxonomy()
        taxonomy_crud.add(get_session, **taxonomy_data["create_another"])
        return taxonomy_crud.select(get_session)

    return _create_taxonomies


@pytest.fixture
def species_classification_data():
    return {
        "create": {
            "object_detection_id": 1,
            "taxonomy_id": 1,
            "clas_model_id": 1,
            "confidence": 0.92,
        },
        "create_another": {
            "object_detection_id": 1,
            "taxonomy_id": 1,
            "clas_model_id": 1,
            "confidence": 0.85,
        },
        "update": {
            "confidence": 0.99,
        },
    }


@pytest.fixture
def created_species_classification(
    get_session,
    species_classification_data,
    created_object_detection,
    created_taxonomy,
    created_ml_model,
):
    def _create_species_classification():
        created_object_detection()  # Ensure an object detection exists before creating a species classification
        created_taxonomy()  # Ensure a taxonomy exists before creating a species classification
        created_ml_model()  # Ensure a model exists before creating a species classification
        return classification_crud.add(
            get_session, **species_classification_data["create"]
        )

    return _create_species_classification


@pytest.fixture
def created_multi_species_classifications(
    get_session, species_classification_data, created_species_classification
):
    def _create_species_classifications():
        created_species_classification()
        classification_crud.add(
            get_session, **species_classification_data["create_another"]
        )
        return classification_crud.select(get_session)

    return _create_species_classifications


@pytest.fixture
def app_user_data():
    return {
        "create": {
            "username": "testuser",
            "password": "encoded-password",
            "full_name": "Test User",
            "is_active": True,
        },
        "create_another": {
            "username": "testuser2",
            "password": "another-encoded-password",
        },
        "update": {
            "full_name": "Updated Test User",
            "password": "updated-encoded-password",
            "is_active": False,
        },
    }


@pytest.fixture
def created_app_user(get_session, app_user_data):
    def _create_app_user():
        return app_user_crud.add(get_session, **app_user_data["create"])

    return _create_app_user


@pytest.fixture
def created_multi_app_users(get_session, app_user_data, created_app_user):
    def _create_app_users():
        created_app_user()
        app_user_crud.add(get_session, **app_user_data["create_another"])
        return app_user_crud.select(get_session)

    return _create_app_users


@pytest.fixture
def detection_correction_data():
    return {
        "create": {
            "object_detection_id": 1,
            "image_capture_id": 1,
            "det_model_id": 1,
            "app_user_id": 1,
            "corrected_bbox": {
                "x_min": 0.11,
                "y_min": 0.11,
                "x_max": 0.155,
                "y_max": 0.155,
            },
            "corrected_class": "rodent",
            "action": "update",
            "comment": "Corrected the detected class and bounding box",
        },
        "create_another": {
            "object_detection_id": None,
            "image_capture_id": 1,
            "det_model_id": 1,
            "app_user_id": 1,
            "corrected_bbox": {
                "x_min": 0.2,
                "y_min": 0.2,
                "x_max": 0.23,
                "y_max": 0.23,
            },
            "corrected_class": "rodent",
            "action": "add",
            "comment": "Adding a new detection",
        },
        "update": {
            "action": "remove",
            "comment": "Removing the detected object",
        },
    }


@pytest.fixture
def created_detection_correction(
    get_session,
    detection_correction_data,
    created_object_detection,
    created_image,
    created_ml_model,
    created_app_user,
):
    def _create_detection_correction():
        created_object_detection()  # Ensure an object detection exists before creating a detection correction
        created_image()  # Ensure an image exists before creating a detection correction
        created_ml_model()  # Ensure a model exists before creating a detection correction
        created_app_user()  # Ensure an app user exists before creating a detection correction
        return detection_correction_crud.add(
            get_session, **detection_correction_data["create"]
        )

    return _create_detection_correction


@pytest.fixture
def created_multi_detection_corrections(
    get_session, detection_correction_data, created_detection_correction
):
    def _create_detection_corrections():
        created_detection_correction()
        detection_correction_crud.add(
            get_session, **detection_correction_data["create_another"]
        )
        return detection_correction_crud.select(get_session)

    return _create_detection_corrections


@pytest.fixture
def classification_correction_data():
    return {
        "create": {
            "species_classification_id": 1,
            "new_obj_det_id": None,
            "app_user_id": 1,
            "corrected_taxonomy_id": 1,
            "action": "update",
            "comment": "Corrected the taxonomy for the classification",
        },
        "create_another": {
            "species_classification_id": None,
            "new_obj_det_id": 1,
            "app_user_id": 1,
            "corrected_taxonomy_id": 1,
            "action": "add",
            "comment": "Adding a new classification correction",
        },
        "update": {
            "action": "update",
            "comment": "Updating the classification correction",
        },
    }


@pytest.fixture
def created_classification_correction(
    get_session,
    created_multi_detection_corrections,
    classification_correction_data,
    created_species_classification,
):
    def _create_classification_correction():
        created_multi_detection_corrections()  # also prepare for create_another case
        created_species_classification()
        return classification_correction_crud.add(
            get_session, **classification_correction_data["create"]
        )

    return _create_classification_correction


@pytest.fixture
def created_multi_classification_corrections(
    get_session,
    classification_correction_data,
    created_classification_correction,
):
    def _create_classification_corrections():
        created_classification_correction()
        classification_correction_crud.add(
            get_session, **classification_correction_data["create_another"]
        )
        return classification_correction_crud.select(get_session)

    return _create_classification_corrections


@pytest.fixture
def analysis_day_data():
    return {
        "create": {
            "camera_id": 1,
            "start_time": datetime(2024, 1, 1, 11, 0, 0, tzinfo=UTC),
            "det_threshold": 0.5,
            "clas_threshold": 0.6,
            "image_count": 20,
        },
        "create_another": {
            "camera_id": 1,
            "start_time": datetime(2024, 1, 2, 11, 0, 0, tzinfo=UTC),
            "det_threshold": 0.0,
            "clas_threshold": 0.0,
            "image_count": 0,  # analyzed, but no images
        },
        "update": {
            "image_count": 25,
        },
    }


@pytest.fixture
def created_analysis_day(get_session, analysis_day_data, created_camera):
    def _create_analysis_day():
        created_camera()  # the camera of the day
        return analysis_day_crud.add(get_session, **analysis_day_data["create"])

    return _create_analysis_day


@pytest.fixture
def created_multi_analysis_days(get_session, analysis_day_data, created_analysis_day):
    def _create_analysis_days():
        created_analysis_day()
        analysis_day_crud.add(get_session, **analysis_day_data["create_another"])
        return analysis_day_crud.select(get_session)

    return _create_analysis_days


@pytest.fixture
def daily_analysis_result_data():
    return {
        "create": {
            "analysis_day_id": 1,
            "det_model_id": 1,
            "taxonomy_id": 1,
            "event_count": 3,
            "total_event_duration": timedelta(minutes=42),
        },
        "create_another": {
            "analysis_day_id": 1,  # the same day, another species
            "det_model_id": 1,
            "taxonomy_id": 2,
            "event_count": 1,
            "total_event_duration": timedelta(seconds=30),
        },
        "update": {
            "event_count": 4,
            "total_event_duration": timedelta(minutes=50),
        },
    }


@pytest.fixture
def event_data():
    return {
        "create": {
            "analysis_day_id": 1,
            "start_time": datetime(2024, 1, 1, 20, 0, 5, tzinfo=UTC),
            "end_time": datetime(2024, 1, 1, 20, 4, 0, tzinfo=UTC),
            "duration": timedelta(minutes=3, seconds=55),
            "det_model_id": 1,
            "taxonomy_id": 1,
            "max_n": 2,
            "taxonomy_count": 6,
            "avg_confidence": 0.85,
            "image_count": 4,
        },
        "create_another": {
            "analysis_day_id": 1,
            "start_time": datetime(2024, 1, 1, 23, 50, 10, tzinfo=UTC),
            "end_time": datetime(2024, 1, 1, 23, 50, 10, tzinfo=UTC),
            "duration": timedelta(seconds=30),  # a single image
            "det_model_id": 1,
            "taxonomy_id": 1,
            "max_n": 1,
            "taxonomy_count": 1,
            "avg_confidence": 0.7,
            "image_count": 1,
        },
        "update": {
            "max_n": 3,
            "avg_confidence": 0.9,
        },
    }


@pytest.fixture
def created_daily_analysis_result(
    get_session,
    daily_analysis_result_data,
    created_analysis_day,
    created_ml_model,
    created_multi_taxonomies,
):
    def _create_daily_analysis_result():
        created_analysis_day()  # the analyzed day (and its camera) of the result
        created_ml_model()  # Ensure a detection model exists before creating a daily analysis result
        created_multi_taxonomies()  # Ensure taxonomies exist before creating a daily analysis result
        return daily_analysis_result_crud.add(
            get_session, **daily_analysis_result_data["create"]
        )

    return _create_daily_analysis_result


@pytest.fixture
def created_multi_daily_analysis_results(
    get_session, daily_analysis_result_data, created_daily_analysis_result
):
    def _create_daily_analysis_results():
        created_daily_analysis_result()
        daily_analysis_result_crud.add(
            get_session, **daily_analysis_result_data["create_another"]
        )
        return daily_analysis_result_crud.select(get_session)

    return _create_daily_analysis_results


@pytest.fixture
def created_event(get_session, event_data, created_daily_analysis_result):
    def _create_event():
        created_daily_analysis_result()  # the day the event belongs to
        return event_crud.add(get_session, **event_data["create"])

    return _create_event


@pytest.fixture
def created_multi_events(get_session, event_data, created_event):
    def _create_events():
        created_event()
        event_crud.add(get_session, **event_data["create_another"])
        return event_crud.select(get_session)

    return _create_events


# fixtures of a camera day as the daily analysis sees it, for the analysis tests and
# the corrections of detections and classifications


@pytest.fixture(autouse=True)
def no_threshold_env(monkeypatch):
    """Keep thresholds of the developer's environment out of the tests."""
    monkeypatch.delenv("DET_CONF_THRESHOLD", raising=False)
    monkeypatch.delenv("CLAS_CONF_THRESHOLD", raising=False)


@pytest.fixture
def setup(get_session):
    session = get_session
    return SimpleNamespace(
        camera1=camera_crud.add(session, name="CAM01", location=(80.6, 7.3)),
        camera2=camera_crud.add(session, name="CAM02", location=(80.7, 7.4)),
        det_model=ml_model_crud.add(session, name="megadetector", task="detection"),
        det_model2=ml_model_crud.add(session, name="yolo", task="detection"),
        clas_model=ml_model_crud.add(session, name="rodent", task="classification"),
        clas_model2=ml_model_crud.add(session, name="other", task="classification"),
        rat=taxonomy_crud.add(session, genus="Rattus", species="rattus"),
        mouse=taxonomy_crud.add(session, genus="Mus", species="musculus"),
        user1=app_user_crud.add(session, username="user1", password="encoded-1"),
        user2=app_user_crud.add(session, username="user2", password="encoded-2"),
    )


@pytest.fixture
def analyzed_image(get_session, setup):
    """An image of camera1, after noon, when the analysis day DAY starts."""
    return add_image(get_session, setup, at(13))


@pytest.fixture
def analyzed_detection(get_session, setup, analyzed_image):
    """A model detection of a rat, already in the daily analysis."""
    detection = add_detection(get_session, setup, analyzed_image, [(setup.rat, 0.9)])
    compute(get_session)
    return detection


@pytest.fixture
def add_user_mouse(get_session, setup, analyzed_image):
    """Add a mouse missed by the models in analyzed_image, as user1."""

    def _add_user_mouse(**kwargs):
        return detection_correction_crud.add_user_defined_detection(
            get_session,
            **{
                "image_capture_id": analyzed_image.id,
                "det_model_id": setup.det_model.id,
                "app_user_id": setup.user1.id,
                "corrected_bbox": NEW_BBOX,
                "corrected_taxonomy_id": setup.mouse.id,
            }
            | kwargs,
        )

    return _add_user_mouse
