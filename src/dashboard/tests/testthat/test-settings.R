source("../../server/settings_server.R", local = TRUE)
source("../../ui/settings.R", local = TRUE)
saved <- new.env()

# Record the values sent to the database by the settings form.
save_camera_settings <- function(...) { saved$values <- list(...); 5L }

# Return a camera with the example coordinates for form tests.
fetch_camera_settings <- function() {
  data.frame(camera_id = 5L, camera_name = "S1Z1-T3", description = "Main entrance camera", lat = 7.001, lon = 81.001, status = "active")
}

test_that("all active users save the current form values", {
  for (user in users$user) testServer(register_settings_server, {
    login_settings(session, user)
    session$setInputs(camera_selection = "5", camera_name = "Renamed", camera_description = "Updated entrance\nNorth-facing", camera_latitude = -7, camera_longitude = 80, camera_status = "inactive", camera_save = 1)
    expect_true(credentials$result)
    expect_true(can_manage_cameras())
    expect_identical(saved$values, list("Renamed", -7, 80, 5L, status = "inactive", description = "Updated entrance\nNorth-facing"))
  })
})


# User can edit main fields, except for ID (That is just for backend use/auto-increment assigned)
test_that("camera forms show name and description without an ID field", {
  for (adding in c(TRUE, FALSE)) {
    html <- as.character(camera_settings_form(fetch_camera_settings(), adding = adding))
    expect_match(html, 'for="camera_name">Camera name</label>')
    expect_match(html, '<textarea id="camera_description"')
    expect_false(grepl("Camera ID", html, fixed = TRUE))
    expect_false(grepl('id="camera_id"', html, fixed = TRUE))
  }
})

# Save a new description or clear it when creating a camera.
test_that("new cameras save the description with no caller-assigned ID", {
  for (description in c("Main entrance camera", "")) testServer(register_settings_server, {
    login_settings(session)
    session$setInputs(camera_add_open = 1)
    session$setInputs(camera_name = "New camera", camera_description = description, camera_latitude = 7, camera_longitude = 81, camera_status = "active", camera_save = 1)
    expect_identical(saved$values[[1]], "New camera")
    expect_null(saved$values[[4]])
    expect_identical(saved$values$description, description)
  })
})

test_that("camera descriptions prefill and reset with the form", {
  testServer(register_settings_server, {
    saved$updates <- list()
    session$sendInputMessage <- function(inputId, message) { saved$updates[[inputId]] <- message }
    update_camera_form(fetch_camera_settings())
    description <- saved$updates$camera_description$value
    update_camera_form()
    expect_identical(description, "Main entrance camera")
    expect_identical(saved$updates$camera_description$value, "")
    expect_identical(saved$updates$camera_name$value, "")
  })
})
test_that("invalid camera statuses cannot reach the database", {
  for (status in c("", "Active", "unknown", NA_character_)) testServer(register_settings_server, {
    saved$values <- NULL
    login_settings(session)
    session$setInputs(camera_selection = "", camera_name = "New", camera_latitude = 0, camera_longitude = 0, camera_status = status, camera_save = 1)
    expect_true(can_manage_cameras())
    expect_null(saved$values)
    expect_match(output$camera_settings$html, 'id="camera_status"')
  })
})

test_that("unknown users cannot forge a camera save", {
  for (user in c("missing", "first-user ", "' OR 1=1 --")) testServer(register_settings_server, {
    saved$values <- NULL
    login_settings(session, user)
    session$setInputs(camera_selection = "", camera_name = "Forged", camera_latitude = 0, camera_longitude = 0, camera_save = 1)
    expect_false(can_manage_cameras())
    expect_null(saved$values)
    expect_false(credentials$result)
  })
})

test_that("logout removes permission to save", {
  testServer(register_settings_server, {
    saved$values <- NULL
    login_settings(session)
    session$setInputs(settings_logout = 1)
    session$setInputs(camera_save = 1)
    expect_false(credentials$result)
    expect_null(credentials$user_info)
    expect_null(saved$values)
  })
})

test_that("wrong and extreme passwords cannot authorize a camera save", {
  for (password in c("", "test-password ", strrep("x", 4096))) testServer(register_settings_server, {
    saved$values <- NULL
    login_settings(session, password = password)
    session$setInputs(camera_save = 1)
    expect_false(credentials$result)
    expect_null(credentials$user_info)
    expect_null(saved$values)
  })
})

test_that("new sessions do not inherit a signed-in account", {
  testServer(register_settings_server, { login_settings(session); expect_true(can_manage_cameras()) })
  testServer(register_settings_server, {
    saved$values <- NULL
    session$setInputs(camera_save = 1)
    expect_false(credentials$result)
    expect_null(credentials$user_info)
    expect_null(saved$values)
  })
})

test_that("all active accounts see camera controls without password hashes", {
  for (user in users$user) testServer(register_settings_server, {
    login_settings(session, user)
    html <- output$camera_settings$html
    expect_match(output$settings_menu$html, "Log out")
    expect_true(grepl("camera_save", html, fixed = TRUE))
    expect_false("password" %in% names(credentials$user_info))
  })
})

test_that("changed or disabled database accounts cannot reuse an existing session", {
  for (field in c("app_user_id", "is_active")) {
    store <- make_auth_store()
    rlang::local_bindings(fetch_auth_user = store$fetch, .env = environment(register_settings_server))
    testServer(register_settings_server, {
      saved$values <- NULL
      login_settings(session)
      store$rows[1, field] <- if (field == "app_user_id") 99L else FALSE
      session$setInputs(camera_save = 1)
      expect_false(can_manage_cameras())
      expect_null(saved$values)
      expect_true(credentials$result)
    })
  }
})

camera_map_logs <- data.frame(camera_name = "S1Z1-T3", date = as.Date(c("2026-09-01", "2026-09-02")),
  lat = 7.001, lon = 81.001, rat_count = c(2, 3), other_count = 0, predator_count = 0, predator_pressure = 0)

# Daily counts are not dependent on camera name, but only on lat/lon of the camera and the detection timestamp
test_that("camera edits update map names and coordinates without changing counts", {
  camera <- transform(fetch_camera_settings(), camera_name = "North entrance", lat = 7.002)
  updated <- update_camera_map_data(camera_map_logs, camera, "S1Z1-T3")
  expect_identical(updated$camera_name, rep("North entrance", 2))
  expect_equal(updated$lat, rep(7.002, 2))
  expect_identical(updated$rat_count, c(2, 3))
})

# Add an empty camera does not change activity statistics
test_that("new cameras appear on each map day with no detections", {
  camera <- transform(fetch_camera_settings(), camera_id = 6L, camera_name = "New camera", lat = 90, lon = 180)
  updated <- update_camera_map_data(camera_map_logs, camera)
  expect_identical(updated$camera_name, c("S1Z1-T3", "S1Z1-T3", "New camera", "New camera"))
  expect_equal(updated$rat_count, c(2, 3, 0, 0))
  expect_equal(updated$lat, c(7.001, 7.001, 90, 90))
})
