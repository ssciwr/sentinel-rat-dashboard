# Manage how labels appear on the map/inspector
predator_pressure_label <- function(pressure) {
  label <- ifelse(pressure > 0, paste0(round(pressure * 100), "%"), "none")
  paste0("Predator pressure: ", label)
}

prey_activity_label <- function(prey_activity) {
  paste0("Prey events: ", round(prey_activity))
}

predator_count_label <- function(predator_count) {
  paste0("Predator events: ", round(predator_count))
}

other_count_label <- function(other_count) {
  paste0("Non-target events: ", round(other_count))
}

total_activity_label <- function(total_activity) {
  paste0("Total events: ", round(total_activity))
}
