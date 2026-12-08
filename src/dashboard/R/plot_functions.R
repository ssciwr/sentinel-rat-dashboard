# Open on the latest calendar month with stored results.
timeline_xaxis <- function(title, analysis_days) {
  month_start <- as.Date(format(max(analysis_days), "%Y-%m-01"))
  next_month <- seq(month_start, by = "month", length.out = 2L)[2L]
  list(
    title = title,
    type = "date",
    range = c(month_start, next_month),
    fixedrange = FALSE
  )
}

# Used by the KPI plot - we could use a library instead, but those also need the type arguments, the data argument,s the style args etc.
spark_plot <- function(data, value, color) {
  plot_ly(
    data,
    x = ~date,
    y = data[[value]],
    type = "scatter",
    mode = "lines+markers",
    color = I(color),
    marker = list(size = 4),
    fill = "tozeroy",
    line = list(width = 2),
    fillcolor = alpha(color, 0.16)
  ) %>%
    layout(
      margin = list(l = 28, r = 12, t = 6, b = 24),
      xaxis = c(timeline_xaxis("", data$date), list(showgrid = FALSE)),
      yaxis = list(title = "", showgrid = TRUE, zeroline = FALSE),
      showlegend = FALSE
    ) %>%
    config(displayModeBar = FALSE)
}
