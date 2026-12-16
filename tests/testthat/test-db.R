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

test_that("species_label names a taxon without a genus", {
  expect_equal(species_label(NULL, NULL, "rodent", c("rodentia", "mammalia")), "rodent")
  expect_equal(species_label(NULL, NULL, NULL, c("muridae", "rodentia")), "muridae")
  expect_equal(species_label(NULL), "unknown")
})

test_that("a detection classified above genus level is converted", {
  models <- reticulate::import("dashboard.db.data_model")
  detected_at <- reticulate::import("datetime")$datetime(2024L, 1L, 1L)
  muridae <- models$Taxonomy(class_name = "mammalia", order = "rodentia", family = "muridae")
  animal <- models$ObjectDetection(
    id = 1L, image_capture_id = 1L, det_model_id = 1L, confidence = 0.9,
    detected_class = "animal", bbox = list(x = 200L, y = 150L), created_at = detected_at,
    species_classifications = list(models$SpeciesClassification(taxonomy = muridae, confidence = 0.7))
  )
  detection <- detection_to_row(animal)
  expect_equal(detection$species, "muridae")
  expect_equal(detection$species_confidence, 0.7)
  expect_equal(detection$role, "not assessed")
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
# Insert the results of two analyzed days inside the test session's transaction.
# Normally, this would be done by the analysis pipeline,
# data here is for testing purpose only.
# The first day has one event. 
# The second day has two: the longer one is the most active,
# the one with the higher max_n the most busy. 
# The results are summarized from the events.
insert_daily_results <- function(session) {
  sql <- reticulate::import("sqlalchemy")
  session$execute(sql$text("
    WITH test_camera AS (
      INSERT INTO camera (name, location, status)
      VALUES ('Camera 1', ST_SetSRID(ST_MakePoint(81.001, 7.001), 4326), 'active') RETURNING id
    ), test_model AS (
      INSERT INTO ml_model (name, task) VALUES ('Model 1', 'detection') RETURNING id
    ), test_taxonomy AS (
      INSERT INTO taxonomy (genus, species, is_predator)
      VALUES ('Rattus', 'rattus', false) RETURNING id
    ), test_day AS (
      INSERT INTO analysis_day (camera_id, start_time, det_threshold, clas_threshold, image_count)
      SELECT test_camera.id, start_time, 0.5, 0.6, 20
      FROM test_camera, (
        VALUES (timestamptz '2024-01-01 12:00:00+00'), (timestamptz '2024-01-02 12:00:00+00')
      ) AS days(start_time)
      RETURNING id, start_time
    ), test_event AS (
      INSERT INTO event (
        analysis_day_id, start_time, end_time, duration, det_model_id, taxonomy_id,
        max_n, taxonomy_count, avg_confidence, image_count
      )
      SELECT test_day.id, event_start, event_start + duration, duration,
             test_model.id, test_taxonomy.id, max_n, 6, 0.85, 5
      FROM test_model, test_taxonomy, (
        VALUES (timestamptz '2024-01-01 20:00:00+00', interval '10 minutes', 2),
               (timestamptz '2024-01-02 20:00:00+00', interval '60 minutes', 3),
               (timestamptz '2024-01-02 23:00:00+00', interval '30 minutes', 4)
      ) AS events(event_start, duration, max_n)
      JOIN test_day ON event_start >= test_day.start_time
                   AND event_start < test_day.start_time + interval '1 day'
      RETURNING id, analysis_day_id, det_model_id, taxonomy_id, duration, max_n
    )
    INSERT INTO daily_analysis_result (
      analysis_day_id, det_model_id, taxonomy_id, event_count, total_event_duration,
      most_active_event_id, most_busy_event_id
    )
    SELECT analysis_day_id, det_model_id, taxonomy_id, count(*), sum(duration),
           (array_agg(id ORDER BY duration DESC))[1], (array_agg(id ORDER BY max_n DESC))[1]
    FROM test_event
    GROUP BY analysis_day_id, det_model_id, taxonomy_id
  "))
}

test_that("fetch_analyses converts results and orders the newest first", {
  session <- create_db_session()
  withr::defer(session$close())
  insert_daily_results(session)
  analyses <- fetch_analyses(session)
  events <- db_module$event_crud$select(session)
  event_ids <- vapply(events, function(event) event$id, integer(1))
  names(event_ids) <- vapply(events, function(event) as.character(event$max_n), character(1))
  camera_id <- camera_crud$select(session)[[1]]$id
  expected_start <- as.POSIXct(c("2024-01-02 12:00", "2024-01-01 12:00"), tz = "UTC")
  expect_equal(analyses$event_count, c(2L, 1L))
  expect_equal(analyses$avg_confidence, c(0.85, 0.85))
  expect_s3_class(analyses$start_time, "POSIXct")
  expect_equal(as.numeric(analyses$start_time), as.numeric(expected_start))
  expect_equal(analyses$camera_id, rep(camera_id, 2))
  expect_s3_class(analyses$total_event_duration, "difftime")
  expect_equal(units(analyses$total_event_duration), "mins")
  expect_equal(as.numeric(analyses$total_event_duration), c(90, 10))
  expect_equal(analyses$most_active_event_id, unname(event_ids[c("3", "2")]))
  expect_equal(analyses$most_busy_event_id, unname(event_ids[c("4", "2")]))
})

test_that("optional_id maps a missing event id to NA", {
  expect_equal(optional_id(NULL), NA_integer_)
  expect_equal(optional_id(5L), 5L)
})

# Pair each daily count with its taxonomy label.
test_that("daily analyses retain species labels", {
  session <- create_db_session()
  withr::defer(session$close())
  insert_daily_results(session)
  by_species <- analysis_rows_with_species(session)
  expect_equal(nrow(by_species), 2L)
  expect_equal(by_species$species_label, rep("Rattus rattus", 2))
  expect_equal(by_species$role, rep("prey", 2))
})
