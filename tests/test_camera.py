import pytest
from sqlalchemy.exc import IntegrityError

from dashboard.db import camera_crud, camera_location_history_crud
from dashboard.db.data_model import Camera, CameraLocationHistory


# AI-Generated
# Keep the map coordinates, defaults, and trimmed name for a new camera.
def test_save_camera_coordinates_creates_map_marker(get_session):
    camera = camera_crud.save_coordinates(
        get_session, name=" Camera 1 ", latitude=7.001, longitude=81.001
    )
    (marker,) = camera_crud.select_map_rows(get_session)
    assert marker["id"] == camera.id
    assert marker["name"] == "Camera 1"
    assert (marker["latitude"], marker["longitude"]) == (7.001, 81.001)
    assert (marker["status"], marker["description"]) == ("active", "")


# AI-Generated
# Move an existing camera with the same name and preserve its optional fields.
def test_save_camera_coordinates_moves_existing_marker(get_session, created_camera):
    camera = created_camera()
    updated = camera_crud.save_coordinates(
        get_session, camera_id=camera.id, name=camera.name, latitude=90, longitude=-180
    )
    (marker,) = camera_crud.select_map_rows(get_session)
    assert updated.id == marker["id"] == camera.id
    assert (marker["latitude"], marker["longitude"]) == (90, -180)
    assert marker["description"] == "Main entrance camera"
    assert marker["status"] == "active"


# AI-Generated
# Update the camera metadata and keep markers ordered by camera ID.
def test_save_camera_coordinates_updates_map_metadata(
    get_session, created_multi_cameras
):
    first, second = created_multi_cameras()
    camera_crud.save_coordinates(
        get_session,
        camera_id=first.id,
        name="Entrance",
        latitude=7.001,
        longitude=81.001,
        status="maintenance",
        description="North entrance",
    )
    markers = camera_crud.select_map_rows(get_session)
    assert [marker["id"] for marker in markers] == [first.id, second.id]
    assert markers[0]["name"] == "Entrance"
    assert (markers[0]["status"], markers[0]["description"]) == (
        "maintenance",
        "North entrance",
    )


@pytest.mark.parametrize(
    ("name", "latitude", "longitude", "camera_id", "error"),
    [
        (" ", 7.001, 81.001, None, "Camera name must contain"),
        ("x" * 256, 7.001, 81.001, None, "Camera name must contain"),
        ("Camera 2", 90.01, 81.001, None, "coordinates are out of range"),
        ("Camera 2", 7.001, -180.01, None, "coordinates are out of range"),
        (" Camera 1 ", 7.001, 81.001, None, "already in use"),
        ("Camera 1", 7.001, 81.001, 999, "already in use"),
        ("Camera 2", 7.001, 81.001, 999, "no longer exists"),
    ],
)
# AI-Generated
# Preserve existing markers and location history when a save is rejected.
def test_rejected_camera_save_preserves_map(
    get_session, created_camera, name, latitude, longitude, camera_id, error
):
    camera = created_camera()
    before = camera_crud.select_map_rows(get_session)
    with pytest.raises(ValueError, match=error):
        camera_crud.save_coordinates(
            get_session,
            name=name,
            latitude=latitude,
            longitude=longitude,
            camera_id=camera_id,
        )
    assert camera_crud.select_map_rows(get_session) == before
    (history,) = camera_location_history_crud.get_by_camera(get_session, camera.id)
    assert history.camera_id == camera.id
    assert history.valid_to is None


def test_add_camera_creates_camera_and_initial_history(
    get_session, created_camera, camera_data, location_text, point_str
):
    created_camera = created_camera()

    assert created_camera.id is not None
    assert created_camera.name == camera_data["create"]["name"]
    assert created_camera.description == camera_data["create"]["description"]
    assert created_camera.status == camera_data["create"]["status"]
    assert location_text(get_session, Camera, created_camera.id) == point_str.format(
        camera_data["create"]["location"][0], camera_data["create"]["location"][1]
    )

    histories = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )
    assert len(histories) == 1
    assert histories[0].camera_id == created_camera.id
    assert histories[0].valid_to is None
    assert location_text(
        get_session, CameraLocationHistory, histories[0].id
    ) == point_str.format(
        camera_data["create"]["location"][0], camera_data["create"]["location"][1]
    )


def test_update_camera_updates_fields_and_location_history(
    get_session, created_camera, camera_data, location_text, point_str
):
    created_camera = created_camera()

    updated_camera = camera_crud.update(
        get_session, created_camera.id, **camera_data["update"]
    )

    assert updated_camera is not None
    assert updated_camera.id == created_camera.id
    assert updated_camera.name == camera_data["update"]["name"]
    assert updated_camera.description == camera_data["update"]["description"]
    assert updated_camera.status == camera_data["update"]["status"]
    assert location_text(get_session, Camera, created_camera.id) == point_str.format(
        camera_data["update"]["location"][0], camera_data["update"]["location"][1]
    )

    histories = camera_location_history_crud.get_by_camera(
        get_session,
        created_camera.id,
    )
    assert len(histories) == 2
    assert histories[0].valid_to is None  # most recent history
    assert histories[1].valid_to is not None
    assert location_text(
        get_session,
        CameraLocationHistory,
        histories[0].id,  # most recent history
    ) == point_str.format(
        camera_data["update"]["location"][0], camera_data["update"]["location"][1]
    )


def test_update_camera_with_same_location_does_not_create_new_history(
    get_session, created_camera, camera_data, location_text, point_str
):
    created_camera = created_camera()

    # Update the camera with the same location
    updated_camera = camera_crud.update(
        get_session,
        created_camera.id,
        name=camera_data["update"]["name"],
        description=camera_data["update"]["description"],
        status=camera_data["update"]["status"],
        location=camera_data["create"]["location"],  # same as initial location
    )

    assert updated_camera is not None
    assert updated_camera.id == created_camera.id
    assert updated_camera.name == camera_data["update"]["name"]
    assert updated_camera.description == camera_data["update"]["description"]
    assert updated_camera.status == camera_data["update"]["status"]
    assert location_text(get_session, Camera, created_camera.id) == point_str.format(
        camera_data["create"]["location"][0], camera_data["create"]["location"][1]
    )

    histories = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )
    assert len(histories) == 1  # No new history should be added


def test_update_camera_with_no_changes_returns_same_object(get_session, created_camera):
    created_camera = created_camera()

    updated_camera = camera_crud.update(get_session, created_camera.id)

    assert updated_camera is not None
    assert updated_camera.id == created_camera.id
    assert updated_camera.name == created_camera.name
    assert updated_camera.description == created_camera.description
    assert updated_camera.status == created_camera.status

    histories = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )
    assert len(histories) == 1  # No new history should be added


def test_update_camera_with_unexpected_fields_raises_error(get_session, created_camera):
    created_camera = created_camera()

    with pytest.raises(ValueError):
        camera_crud.update(get_session, created_camera.id, unexpected_field="value")


def test_history_get_by_camera_returns_ordered_histories(
    get_session, created_camera, camera_data
):
    created_camera = created_camera()

    # Update the camera to create a second history entry
    camera_crud.update(get_session, created_camera.id, **camera_data["update"])

    histories = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )

    assert len(histories) == 2
    assert histories[0].valid_to is None  # most recent history
    assert histories[1].valid_to is not None  # older history


def test_history_update_valid_to_most_recent_history(
    get_session, created_camera, camera_data
):
    created_camera = created_camera()

    current_history = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )[0]

    assert current_history.valid_to is None

    # Update the camera to create a second history entry
    camera_crud.update(get_session, created_camera.id, **camera_data["update"])

    updated_history = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )[1]  # the older history should now have a valid_to timestamp

    assert updated_history is not None
    assert updated_history.valid_to is not None


def test_delete_old_camera_history_removes_obsolete_histories(
    get_session, created_camera, camera_data
):
    created_camera = created_camera()

    # Update the camera to create a second history entry
    camera_crud.update(get_session, created_camera.id, **camera_data["update"])

    # Now delete obsolete histories (should keep the most recent one)
    deleted = camera_location_history_crud.delete_old_camera_history(
        get_session, created_camera.id
    )

    assert deleted is True

    histories = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )
    assert len(histories) == 1  # Only the most recent history should remain
    assert (
        histories[0].valid_to is None
    )  # The remaining history should be the most recent one


def test_refuse_direct_add_update_delete(get_session, created_camera):
    created_camera = created_camera()
    created_history = camera_location_history_crud.get_by_camera(
        get_session, created_camera.id
    )[0]

    with pytest.raises(NotImplementedError):
        camera_location_history_crud.add(
            get_session,
            camera_id=created_camera.id,
            location="POINT(7.1234 50.5678)",
        )

    with pytest.raises(NotImplementedError):
        camera_location_history_crud.update(
            get_session, created_history.id, {"valid_to": "2024-01-01T00:00:00Z"}
        )

    with pytest.raises(NotImplementedError):
        camera_location_history_crud.delete(get_session, created_history.id)


# The database refuses two cameras with the same name, so that data like the
# environmental CSVs can find a camera by its name.
def test_camera_name_is_unique_in_the_database(get_session, created_camera):
    camera = created_camera()

    with pytest.raises(IntegrityError, match="camera_name_key"):
        camera_crud.add(get_session, name=camera.name, location=(0, 0))
    get_session.rollback()
