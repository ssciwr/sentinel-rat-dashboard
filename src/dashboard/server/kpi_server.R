# Display daily activity from the database for KPIs
register_kpi_server <- function(output) {
  output$ratSpark <- renderPlotly({
    spark_plot(activity_logs, "rat_count", "#ffe254")
  })

  output$otherSpark <- renderPlotly({
    spark_plot(activity_logs, "other_count", "#386a48")
  })

  output$predSpark <- renderPlotly({
    spark_plot(activity_logs, "predator_pressure_pct", predator_colour_hex)
  })

  output$kpiConsolePlot <- renderPlotly({
    plot_ly(kpi_console_data, x = ~date, mode = "lines+markers", marker = list(size = 4), line = list(width = 2)) %>%
      add_trace(type = "scatter", y = ~rodent_index, name = "Rodent abundance", color = I("#ffe254")) %>%
      add_trace(type = "scatter", y = ~non_target_index, name = "Non-target activity", color = I("#386a48")) %>%
      add_trace(type = "scatter", y = ~predator_index, name = "Predator pressure", color = I(predator_colour_hex)) %>%
      layout(
        dragmode = "pan",
        margin = list(l = 48, r = 24, t = 10, b = 40),
        xaxis = timeline_xaxis("Time", kpi_console_data$date),
        yaxis = list(title = "Normalised score", range = c(0, 100)),
        legend = list(orientation = "h", x = 0, y = 1.12)
      ) %>%
      config(scrollZoom = TRUE, displayModeBar = TRUE)
  })
}
