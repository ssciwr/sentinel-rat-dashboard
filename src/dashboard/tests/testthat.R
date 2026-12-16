library(testthat)

test_dir(if (dir.exists("frontend/tests/testthat")) {
  "frontend/tests/testthat"
} else {
  "tests/testthat"
})
