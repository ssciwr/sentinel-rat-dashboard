test_that("fetch_detections returns empty data frame initially", {
  result <- fetch_detections()
  expect_s3_class(result, "data.frame")
  expect_equal(nrow(result), 0)
})

test_that("a detection without a species classification keeps its box and confidence", {
  models <- reticulate::import("dashboard.db.data_model")
  detected_at <- reticulate::import("datetime")$datetime(2024L, 1L, 1L)
  vehicle <- models$ObjectDetection(id = 1L, image_capture_id = 1L, det_model_id = 1L,
                                    confidence = 0.88, detected_class = "vehicle",
                                    bbox = list(x = 200L, y = 150L), created_at = detected_at)
  detection <- detection_to_row(vehicle)
  expect_equal(detection$confidence, 0.88)
  expect_equal(detection$bbox, "x: 200, y: 150")
  expect_equal(detection$detected_class, "vehicle")
  expect_true(all(is.na(detection[c("species", "species_confidence", "role")])))
})

test_that("predator_label maps is_predator to a role", {
  expect_equal(predator_label(TRUE), "predator")
  expect_equal(predator_label(FALSE), "prey")
  expect_equal(predator_label(NULL), "not assessed")
  expect_equal(predator_label(NA), "not assessed")
})

test_that("species_label prefers the common name", {
  genus <- "Rattus"
  species <- "rattus"
  binomial <- "Rattus rattus"

  expect_equal(species_label(genus, species, "black rat"), "black rat")
  expect_equal(species_label(genus, species, ""), binomial)
  expect_equal(species_label(genus, species), binomial)
  expect_equal(species_label(genus, binomial), binomial)
  expect_equal(species_label(genus), genus)
})

test_that("camera settings returns an empty data frame before cameras are added", {
  cameras <- fetch_camera_settings()
  expect_s3_class(cameras, "data.frame")
  expect_equal(nrow(cameras), 0L)
  expect_equal(ncol(cameras), 0L)
})

test_that("camera settings saves map coordinates and metadata", {
  camera_id <- save_camera_settings("Camera 1", 7.001, 81.001, status = "maintenance",
                                    description = "Main entrance camera")
  withr::defer(camera_crud$delete(db_session, camera_id))
  cameras <- fetch_camera_settings()
  expect_equal(cameras$camera_id, camera_id)
  expect_equal(cameras$camera_name, "Camera 1")
  expect_equal(c(cameras$lat, cameras$lon), c(7.001, 81.001))
  expect_equal(c(cameras$status, cameras$description), c("maintenance", "Main entrance camera"))
})

test_that("fetch_analyses returns an empty data frame before results are added", {
  analyses <- fetch_analyses()
  expect_s3_class(analyses, "data.frame")
  expect_equal(nrow(analyses), 0L)
  expect_equal(ncol(analyses), 0L)
  expect_null(analysis_rows_with_species())
})

# AI-Generated
# Read the same camera back after updating its map coordinates.
test_that("camera settings preserve the camera ID and status", {
  name <- basename(tempfile("test-camera-"))
  camera_id <- save_camera_settings(name, 7.001, 81.001, status = "inactive")
  withr::defer(camera_crud$delete(db_session, camera_id))
  expect_equal(save_camera_settings(name, -7, 180, camera_id = camera_id), camera_id)
  cameras <- fetch_camera_settings()
  camera <- cameras[match(camera_id, cameras$camera_id), ]
  expect_equal(c(camera$lat, camera$lon), c(-7, 180))
  expect_equal(c(camera$camera_name, camera$status), c(name, "inactive"))
})

# AI-Generated
# Insert two daily counts inside the test session's transaction.
insert_daily_counts <- function(session) {
  sql <- reticulate::import("sqlalchemy")
  session$execute(sql$text("
    WITH test_camera AS (
      INSERT INTO camera (name, location, status)
      VALUES ('Camera 1', ST_SetSRID(ST_MakePoint(81.001, 7.001), 4326), 'active') RETURNING id
    ), test_model AS (
      INSERT INTO ml_model (name, task) VALUES ('Model 1', 'detection') RETURNING id
    ), test_taxonomy AS (
      INSERT INTO taxonomy (genus, species, is_predator)
      VALUES ('Rattus', 'rattus', FALSE) RETURNING id
    )
    INSERT INTO daily_analysis_result (
      camera_id, det_model_id, taxonomy_id, start_time, end_time,
      taxonomy_count, avg_confidence, det_threshold, clas_threshold, image_count
    )
    SELECT test_camera.id, test_model.id, test_taxonomy.id, start_time, start_time + interval '1 day',
           taxonomy_count, avg_confidence, 0.5, 0.6, 20
    FROM test_camera, test_model, test_taxonomy, (
      VALUES (timestamptz '2024-01-01 00:00:00+00', 10, 0.85),
             (timestamptz '2024-01-02 00:00:00+00', 15, 0.80)
    ) AS counts(start_time, taxonomy_count, avg_confidence)
  "))
}

test_that("fetch_analyses converts results and orders the newest first", {
  session <- create_db_session()
  withr::defer(session$close())
  insert_daily_counts(session)
  analyses <- fetch_analyses(session)
  expected_start <- as.POSIXct(c("2024-01-02", "2024-01-01"), tz = "UTC")
  expect_equal(analyses$taxonomy_count, c(15L, 10L))
  expect_s3_class(analyses$start_time, "POSIXct")
  expect_equal(as.numeric(analyses$start_time), as.numeric(expected_start))
  expect_equal(as.numeric(analyses$end_time), as.numeric(expected_start + 86400))
  expect_equal(analyses$avg_confidence, c(0.80, 0.85))
})

# Pair each daily count with its taxonomy label.
test_that("daily analyses retain species labels", {
  session <- create_db_session()
  withr::defer(session$close())
  insert_daily_counts(session)
  by_species <- analysis_rows_with_species(session)
  expect_equal(nrow(by_species), 2L)
  expect_equal(by_species$species_label, rep("Rattus rattus", 2))
  expect_equal(by_species$role, rep("prey", 2))
})
