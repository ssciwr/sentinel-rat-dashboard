AUTH_PACKAGES <- c("shinymanager", "scrypt")
CRAN_REPOSITORY <- "https://cran.r-project.org"

# packages the dashboard needs at runtime
packages <- c(
  "shiny",
  "conductor",
  AUTH_PACKAGES,
  "bslib",
  "leaflet",
  "plotly",
  "scales",
  "dplyr",
  "ggplot2",
  "xml2",
  "reticulate"
)
# packages only needed to run the tests and coverage (CI, local development); the
# Docker image skips them with INSTALL_DEV_PACKAGES=false
DEV_PACKAGES <- c("testthat", "covr")
if (!identical(tolower(Sys.getenv("INSTALL_DEV_PACKAGES", "true")), "false")) {
  packages <- c(packages, DEV_PACKAGES)
}

package_repositories <- getOption("repos", c(CRAN = CRAN_REPOSITORY))
package_repositories[package_repositories == "@CRAN@"] <- CRAN_REPOSITORY

install.packages(
  setdiff(packages, AUTH_PACKAGES),
  repos = package_repositories
)
install.packages(AUTH_PACKAGES, repos = CRAN_REPOSITORY)

# loading each package also checks that the system libraries it links to are
# present, so a missing one fails here (and the Docker build) instead of at runtime
missing_packages <- packages[!vapply(packages, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing_packages) > 0) {
  stop(
    "Packages that could not be installed or loaded: ", paste(missing_packages, collapse = ", "),
    call. = FALSE
  )
}
