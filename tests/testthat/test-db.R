test_that("fetch_detections returns empty data frame initially", {
  result <- fetch_detections()
  expect_s3_class(result, "data.frame")
  expect_equal(nrow(result), 0)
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

# AI-Generated
# Check empty camera and analysis results on the CI database.
test_that("the empty database has no cameras or daily analyses", {
  expect_equal(fetch_camera_settings(), data.frame())
  expect_equal(fetch_analyses(), data.frame())
  expect_null(analysis_rows_with_species())
})

# AI-Generated
# Read the same camera back after updating its map coordinates.
test_that("camera settings preserve the camera ID and status", {
  name <- basename(tempfile("test-camera-"))
  camera_id <- save_camera_settings(name, 7.001, 81.001, status = "inactive")
  session <- create_db_session()
  withr::defer({
    camera_crud$delete(session, camera_id)
    session$close()
  })
  expect_equal(save_camera_settings(name, -7, 180, camera_id = camera_id), camera_id)
  cameras <- fetch_camera_settings()
  camera <- cameras[match(camera_id, cameras$camera_id), ]
  expect_equal(c(camera$lat, camera$lon), c(-7, 180))
  expect_equal(c(camera$camera_name, camera$status), c(name, "inactive"))
})

# AI-Generated
# Seed two daily counts inside the session so closing it rolls back the test data.
seed_daily_counts <- function(session) {
  sql <- reticulate::import("sqlalchemy")
  invisible(session$execute(sql$text("
    WITH test_camera AS (
      INSERT INTO camera (name, location, status)
      VALUES ('R coverage camera', ST_SetSRID(ST_Point(81.001, 7.001), 4326), 'active')
      RETURNING id
    ), test_model AS (
      INSERT INTO ml_model (name, task) VALUES ('R coverage model', 'detection') RETURNING id
    ), test_taxonomy AS (
      INSERT INTO taxonomy (genus, species, is_predator)
      VALUES ('Rattus', 'rattus', FALSE) RETURNING id
    )
    INSERT INTO daily_analysis_result (
      camera_id, det_model_id, taxonomy_id, start_time, end_time,
      taxonomy_count, avg_confidence, det_threshold, clas_threshold, image_count
    )
    SELECT test_camera.id, test_model.id, test_taxonomy.id, day, day + INTERVAL '1 day',
           count, 0.9, 0, 0, 5
    FROM test_camera, test_model, test_taxonomy,
         (VALUES (TIMESTAMPTZ '2024-01-01 00:00:00+00', 2),
                 (TIMESTAMPTZ '2024-01-02 00:00:00+00', 3)) AS daily_counts(day, count)
  ")))
}

# AI-Generated
# Keep the newest count first and pair each count with its taxonomy label.
test_that("daily analyses retain dates and species labels", {
  session <- create_db_session()
  withr::defer(session$close())
  seed_daily_counts(session)
  analyses <- fetch_analyses(session)
  by_species <- analysis_rows_with_species(session)
  expect_equal(analyses$taxonomy_count, c(3L, 2L))
  expect_equal(as.Date(analyses$start_time, tz = "UTC"), as.Date(c("2024-01-02", "2024-01-01")))
  expect_equal(by_species$species_label, rep("Rattus rattus", 2))
  expect_equal(by_species$role, rep("prey", 2))
})
