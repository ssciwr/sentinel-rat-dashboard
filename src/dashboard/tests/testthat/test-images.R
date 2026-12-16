source("../../R/image_functions.R", local = TRUE)

test_that("image paths are read relative to the watch folder", {
  expect_identical(image_file_path("cam/a.jpg", "/data/images"), "/data/images/cam/a.jpg")
  # e.g. the stored_path of a moved image
  expect_identical(image_file_path("/archive/a.jpg", "/data/images"), "/archive/a.jpg")
  # a moved image that is not kept has no path
  expect_null(image_file_path("", "/data/images"))
  expect_null(image_file_path(NA_character_, "/data/images"))
})

test_that("an image in a camera folder of the watch folder is shown", {
  watch_folder <- withr::local_tempdir()
  withr::local_envvar(WATCH_FOLDER_DOCKER = watch_folder)
  dir.create(file.path(watch_folder, "cam"))
  writeBin(as.raw(1:3), file.path(watch_folder, "cam", "a.jpg"))
  expect_identical(camera_frame_image(data.frame(image_path = "cam/a.jpg")), "data:image/jpeg;base64,AQID")
  expect_null(camera_frame_image(data.frame(image_path = "cam/deleted.jpg")))
})
