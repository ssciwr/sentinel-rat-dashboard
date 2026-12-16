library(dplyr)

# AI generated helper for the tests below:
correction_server <- function(input, output, session) {
  for (source_file in c("server/annotation_server.R", "R/image_functions.R", "R/label_functions.R", "ui/components/icons.R", "ui/settings.R")) {
    source(file.path("../..", source_file), local = TRUE)
  }
  camera_images <- reactiveVal(data.frame(
    image_id = "1", camera_name = "Test camera", date = as.Date("2026-09-01"),
    timestamp = as.POSIXct("2026-09-01 08:30:00", tz = "UTC"), detection_count = 1L,
    image_path = dashboard_test_image
  ))
  detections <- data.frame(
    image_id = "1", detection_id = "1", x_min = 0.1, y_min = 0.2, x_max = 0.4, y_max = 0.5,
    label = "Rattus rattus", confidence = 0.9, origin_type = "model", origin_name = "Test model"
  )
  map_snapshot <- function(value, camera_logs = NULL) {
    data.frame(camera_id = 1L, camera_name = "Test camera", rodent_activity = 3L, predator_count = 1L, other_count = 2L, total_activity = 6L)
  }
  selected_map_day <- function(value) as.Date("2026-09-01")
  species_correction <- list(
    event_type = "species_changed", image_id = "1", detection_id = "1",
    species = "Mus musculus", annotations = list(list(id = "1", properties = list(Species = "Mus musculus")))
  )
  editor_store <- new.env(parent = emptyenv())
  editor_store$detections <- list()
  editor_store$messages <- list()

  session$sendCustomMessage <- function(type, message) editor_store$messages[[type]] <- message
  fetch_saved_image_annotations <- function(image_id) image_annotations(image_id, detections)
  fetch_annotation_data <- function(camera_id, day) {
    stopifnot(camera_id == 1L, day == as.Date("2026-09-01"))
    list(images = camera_images(), detections = detections)
  }
  save_correction <- function(payload, app_user_id) {
    if (isTRUE(editor_store$fail)) stop("private-database-detail")
    detection_id <- payload$detection_id
    if (payload$event_type == "bbox_created") detection_id <- "added-42"
    if (!detection_id %in% c("1", "added-42")) stop("unknown detection")
    editor_store$detections[[detection_id]] <- list(species = payload$species, reviewer = app_user_id)
    list(target_id = detection_id, analysis_warning = FALSE)
  }
  store <- make_auth_store()
  auth <- register_auth_server(input, session, store$fetch)
  state <- list(
    selected_camera_name = reactiveVal("Test camera"), selected_image_index = reactiveVal(1),
    camera_day_logs = reactiveVal(data.frame()),
    last_correction = reactiveVal(NULL), annotation_modal_open = reactiveVal(FALSE),
    annotation_overrides = reactiveVal(list())
  )
  register_annotation_server(input, output, session, state, auth, save_correction)
}


test_that("the camera frame offers detection editing with or without a signed-in account", {
  for (signed_in in c(FALSE, TRUE)) testServer(correction_server, {
    if (signed_in) login_settings(session)
    inspector <- output$inspector_panel$html
    controls <- xml2::read_html(output$camera_editor_button$html)
    edit_button <- xml2::xml_find_first(controls, '//button[@id="open_annotation"]')
    expect_equal(trimws(xml2::xml_text(edit_button)), "Edit detections")
    expect_length(xml2::xml_find_all(edit_button, ".//i"), 0)
    expect_no_match(output$camera_image_panel$html, 'id="open_annotation"')
    download <- xml2::xml_find_first(xml2::read_html(inspector), '//a[@id="download_detections"]')
    expect_equal(trimws(xml2::xml_text(download)), "Data")
    expect_equal(xml2::xml_attr(xml2::xml_find_first(download, ".//use"), "href"), "icons/bootstrap-icons.svg#download")
    session$setInputs(open_annotation = 1)
    expect_identical(editor_store$messages$open_annotation_modal$editable, signed_in)
  })
})

# AI-Generated
test_that("the image preview shows the time, date, and image position in order", {
  testServer(correction_server, {
    frame <- xml2::read_html(output$camera_image_panel$html)
    image_details <- xml2::xml_find_all(frame, '//div[@class="camera-index"]/div')
    expect_equal(xml2::xml_text(image_details), c("Recorded at 08:30 UTC · 2026-09-01", "Image 1/1"))
    expect_length(xml2::xml_find_all(frame, '//div[@class="camera-controls"]/following-sibling::div[@id="camera_editor_button"]'), 1)
    expect_no_match(output$camera_image_panel$html, "1 detection")
    box <- xml2::xml_find_first(frame, '//div[@class="preview-bbox"]')
    expect_equal(xml2::xml_attr(box, "style"), "left: 10.000%; top: 20.000%; width: 30.000%; height: 30.000%;")
    expect_no_match(output$camera_image_panel$html, 'id="(next|prev)_camera_image"')
  })
})

# AI-Generated
test_that("the header shows camera-day totals with separate species badges", {
  testServer(correction_server, {
    inspector <- output$inspector_panel$html
    header <- xml2::xml_find_first(xml2::read_html(inspector), '//div[@class="inspector-header"]')
    badges <- xml2::xml_find_all(header, './/span[contains(@class, "badge bg-light")]')
    expect_match(xml2::xml_text(header), "6 Events")
    expect_equal(xml2::xml_text(badges), c("Prey: 3", "Predator: 1", "Non-target: 2"))
    expect_match(inspector, "Loading camera image")
  })
})

# AI-Generated
test_that("navigation is available only in the direction of another capture", {
  testServer(correction_server, {
    camera_images(rbind(camera_images(), transform(camera_images(), image_id = "2")))
    expect_match(output$camera_image_panel$html, 'id="next_camera_image"')
    expect_no_match(output$camera_image_panel$html, 'id="prev_camera_image"')
    session$setInputs(next_camera_image = 1, open_annotation = 1)
    expect_match(output$camera_image_panel$html, 'id="prev_camera_image"')
    expect_no_match(output$camera_image_panel$html, 'id="next_camera_image"')
    expect_equal(editor_store$messages$open_annotation_modal$index, 2)
    session$setInputs(annotation_frame_step = list(step = 1))
    expect_equal(state$selected_image_index(), 2)
  })
})

# AI-Generated
test_that("both views can step back without wrapping past the first capture", {
  testServer(correction_server, {
    camera_images(rbind(camera_images(), transform(camera_images(), image_id = "2")))
    session$setInputs(next_camera_image = 1)
    session$setInputs(prev_camera_image = 1)
    expect_equal(state$selected_image_index(), 1)
    session$setInputs(next_camera_image = 2, open_annotation = 1)
    session$setInputs(annotation_frame_step = list(step = -1))
    expect_equal(editor_store$messages$open_annotation_modal$index, 1)
    session$setInputs(annotation_frame_step = list(step = -1, nonce = 2))
    expect_equal(state$selected_image_index(), 1)
  })
})

test_that("Corrections data corresponds to the open inspector window (only)", {
  testServer(correction_server, {
    session$setInputs(detection_annotation_changed = species_correction)
    expect_false(state$annotation_modal_open())
    expect_null(state$last_correction())
    expect_identical(state$annotation_overrides(), list())
  })
})

# AI-Generated minor tests about basic UI functionality
test_that("closing the camera view clears its contents", {
  testServer(correction_server, {
    session$setInputs(close_inspector = 1)
    expect_null(state$selected_camera_name())
    expect_null(output$inspector_panel)
    expect_false(state$annotation_modal_open())
  })
})

test_that("signing out or losing access prevents corrections in an open editor", {
  for (logout in c(TRUE, FALSE)) testServer(correction_server, {
    login_settings(session)
    session$setInputs(open_annotation = 1)
    saved_annotations <- state$annotation_overrides()[["1"]]
    if (logout) session$setInputs(settings_logout = 1) else store$rows$is_active[1] <- FALSE
    session$setInputs(detection_annotation_changed = species_correction)
    expect_identical(editor_store$detections, list())
    expect_identical(state$annotation_overrides()[["1"]], saved_annotations)
    expect_identical(editor_store$messages$restore_annotations$annotations, saved_annotations)
  })
})

test_that("signed-in reviewers save corrections under their account", {
  testServer(correction_server, {
    login_settings(session)
    session$setInputs(open_annotation = 1)
    expect_true(state$annotation_modal_open())
    session$setInputs(detection_annotation_changed = species_correction)
    expect_match(state$last_correction(), "^Saved.*Mus musculus")
    expect_identical(editor_store$detections[["1"]]$reviewer, 1L)
    expect_identical(state$annotation_overrides()[["1"]], species_correction$annotations)
    expect_identical(output$annotation_save_status, "Changes saved automatically.")
  })
})

test_that("failed saves restore the saved boxes without exposing database errors", {
  testServer(correction_server, {
    login_settings(session)
    session$setInputs(open_annotation = 1)
    editor_store$fail <- TRUE
    session$setInputs(detection_annotation_changed = species_correction)
    expect_match(state$last_correction(), "^Not saved")
    expect_identical(editor_store$detections, list())
    expect_match(editor_store$messages$restore_annotations$annotations[[1]]$properties$Species, "Rattus rattus")
    expect_false(grepl("private-database-detail", output$correction_status$html, fixed = TRUE))
    expect_match(output$annotation_save_status, "boxes were restored.", fixed = TRUE)
  })
})

test_that("signed-out visitors cannot submit box or species changes", {
  for (event_type in c("bbox_created", "bbox_edited", "bbox_deleted", "species_changed")) testServer(correction_server, {
    session$setInputs(open_annotation = 1)
    saved_annotations <- state$annotation_overrides()[["1"]]
    session$setInputs(detection_annotation_changed = modifyList(species_correction, list(event_type = event_type)))
    expect_match(state$last_correction(), "^Not saved")
    expect_identical(editor_store$detections, list())
    expect_identical(state$annotation_overrides()[["1"]], saved_annotations)
  })
})

test_that("created boxes keep their saved identity on subsequent edits", {
  testServer(correction_server, {
    login_settings(session)
    session$setInputs(open_annotation = 1)
    session$setInputs(detection_annotation_changed = modifyList(species_correction, list(event_type = "bbox_created", detection_id = "browser-uuid")))
    session$setInputs(detection_annotation_changed = modifyList(species_correction, list(event_type = "bbox_edited", detection_id = "browser-uuid")))
    expect_identical(names(editor_store$detections), "added-42")
    expect_identical(editor_store$detections[["added-42"]]$species, "Mus musculus")
    expect_match(state$last_correction(), "^Saved.*bbox_edited")
  })
})
