# Set up the annotation server/DB connection (this is seperate from db.R / server.R to modularize, as this functionality,
# besides the date and the camera ID, is not spatial and separate to the heatmap data, legends, heatmap color, UI selectors like thresholds, and KPI information)
# This should keep this code self-contained and easier to review/modify (e.g. with AI)


# Note: This is very complex and mixes communicating with the Annotorious JS / annotorious UI in the second half with DB functions (top half/reticulate)
# I would try and simplify this further, it is tricky to achieve the interactive data functionality of drawing bboxes, holding draft client side data and loading/updating the DB.
# The second half might be worth further simplification. There could be R modules that can handle it, none seemed that obvious so far. I already removed one previous overcomplicated approach that AI suggested by default.


register_annotation_server <- function(input, output, session, state, auth = NULL, save_correction = save_detection_annotation) {
  annotation_targets <- new.env(parent = emptyenv())
  annotation_save_status <- reactiveVal(NULL)
  sign_in_to_edit <- "Sign in to edit detections."
  output$annotation_save_status <- renderText(annotation_save_status())
  outputOptions(output, "annotation_save_status", suspendWhenHidden = FALSE)
	selected_camera_record <- reactive({
    req(state$selected_camera_name())
    map_snapshot(input$time_slider, camera_logs = state$camera_day_logs()) %>%
      filter(camera_name == state$selected_camera_name()) %>%
      slice(1)
  })

  selected_camera_day <- reactive({
    camera <- selected_camera_record()
    req(nrow(camera) == 1)
    tryCatch(
      fetch_annotation_data(camera$camera_id, selected_map_day(input$time_slider)),
      error = function(error) {
        message("Camera images could not be loaded: ", conditionMessage(error))
        validate(need(FALSE, "Camera images could not be loaded. Please reopen the inspector."))
      }
    )
  })

  selected_camera_images <- reactive(selected_camera_day()$images)

# Render camera image with it's annotation bboxes and labelled classes on the frontend
  send_annotation_editor_frame <- function(open = TRUE) {
    images <- selected_camera_images()
    if (nrow(images) == 0) {
      return()
    }
    index <- min(max(state$selected_image_index(), 1), nrow(images))
    state$selected_image_index(index)
    image_id <- images$image_id[index]
    annotations <- tryCatch(fetch_saved_image_annotations(image_id), error = function(error) {
      message("Saved annotations could not be loaded: ", conditionMessage(error))
      NULL
    })
    if (is.null(annotations)) {
      showNotification("Saved annotations could not be loaded. Please try again.", type = "error")
      return(FALSE)
    }
    frame <- camera_frame_payload(images[index, ], annotations)
    if (is.null(frame$image_url)) {
      showNotification("This camera image is unavailable and cannot be edited.", type = "error")
      return(FALSE)
    }
    annotations_by_image <- state$annotation_overrides()
    annotations_by_image[[image_id]] <- annotations
    state$annotation_overrides(annotations_by_image)
    state$annotation_modal_open(TRUE)
    editable <- !is.null(auth) && auth$can_manage_cameras()
    annotation_save_status(if (editable) "Changes save automatically." else sign_in_to_edit)
    # Annotorious and a html template plus some light JS code takes care of parsing this, displaying editable bbxoes and letting the suer return updated annotation data
    session$sendCustomMessage(
      "open_annotation_modal",
      list(
        image = frame,
        index = index,
        total = nrow(images),
        open = open,
        editable = editable
      )
    )
    TRUE
  }

  selected_detection_export <- reactive({
    req(state$selected_camera_name())
    images <- selected_camera_images()
    if (nrow(images) == 0) {
      return(data.frame(detection_time = character(), genus_detected = character()))
    }
    selected_camera_day()$detections %>%
      inner_join(select(images, image_id, timestamp), by = "image_id") %>%
      transmute(
        detection_time = format(timestamp, "%Y-%m-%d %H:%M:%S UTC"),
        genus_detected = genus_detected
      )
  })

  # state$selected_camera_name being null makes the normal map display and this inspector view disappear.
  observeEvent(input$close_inspector, {
    state$selected_camera_name(NULL)
  })

  # Manage pagination as such through out lsit of detections for this camera
  observeEvent(input$prev_camera_image, {
    req(state$selected_image_index() > 1)
    state$selected_image_index(state$selected_image_index() - 1)
  })

  observeEvent(input$next_camera_image, {
    images <- selected_camera_images()
    req(state$selected_image_index() < nrow(images))
    state$selected_image_index(state$selected_image_index() + 1)
  })

  observeEvent(input$open_annotation, {
    images <- selected_camera_images()
    if (nrow(images) == 0) {
      showNotification("No detections to modify for this camera day.", type = "message")
      return()
    }
    send_annotation_editor_frame(TRUE)
  })

  observeEvent(input$annotation_frame_step, {
    req(state$annotation_modal_open())
    images <- selected_camera_images()
    req(nrow(images) > 0)
    step <- as.integer(input$annotation_frame_step$step)
    req(length(step) == 1, step %in% c(-1L, 1L))
    previous_index <- state$selected_image_index()
    next_index <- previous_index + step
    req(next_index >= 1, next_index <= nrow(images))
    state$selected_image_index(next_index)
    if (!send_annotation_editor_frame(TRUE)) state$selected_image_index(previous_index)
  })

  observeEvent(input$annotation_modal_closed, {
    state$annotation_modal_open(FALSE)
  })

  # main function where we process updates from the annotoriosu powered, html template + partly JS controlled bbox editign
  observeEvent(input$detection_annotation_changed, {
    req(state$annotation_modal_open())
    payload <- input$detection_annotation_changed
    event_type <- payload$event_type
    if (is.null(event_type) || !event_type %in% c("bbox_created", "bbox_edited", "bbox_deleted", "species_changed")) return()
    detection_id <- if (is.null(payload$detection_id)) "new detection" else payload$detection_id
    image_id <- payload$image_id
    species <- if (is.null(payload$species)) "unlabelled" else payload$species
    images <- selected_camera_images()
    req(nrow(images) > 0, identical(image_id, images$image_id[state$selected_image_index()]))


    editable <- !is.null(auth) && auth$can_manage_cameras()
    saved <- if (!editable) {
      showNotification(sign_in_to_edit, type = "warning")
      NULL
    } else {
      annotation_key <- paste(image_id, detection_id, sep = "/") # ID fo the image is used as a reference
      if (!is.null(annotation_targets[[annotation_key]])) payload$detection_id <- annotation_targets[[annotation_key]]
      tryCatch({
        result <- save_correction(payload, auth$credentials$user_info$app_user_id)
        annotation_targets[[annotation_key]] <- result$target_id
        result
      }, error = function(error) {
        message("Annotation save failed: ", conditionMessage(error))
        showNotification("Correction could not be saved. Check the species and box, then try again.", type = "error")
        NULL
      })
    }
    annotations_by_image <- state$annotation_overrides()
    if (is.null(saved)) {
      annotation_save_status(if (editable) "Changes could not be saved. The previous saved boundary boxes were restored." else sign_in_to_edit)
      state$last_correction("Not saved. The last saved annotations have been restored.")
      session$sendCustomMessage("restore_annotations", list(image_id = image_id, annotations = annotations_by_image[[image_id]]))
      return()
    }
    if (isTRUE(saved$analysis_warning)) {
      showNotification("Correction saved, but daily results could not be updated because some images were deleted.", type = "warning")
    }
    annotation_save_status("Changes saved automatically.")
    if (is.list(payload$annotations)) {
      annotations_by_image[[image_id]] <- payload$annotations
      state$annotation_overrides(annotations_by_image)
    }
    bbox <- payload$bbox
    bbox_summary <- NULL
    bbox_coordinates <- unlist(bbox[c("x_min", "y_min", "x_max", "y_max")], use.names = FALSE) # relative to the image size (0 to 1)
    if (is.numeric(bbox_coordinates) && length(bbox_coordinates) == 4 && all(is.finite(bbox_coordinates))) {
      bbox_summary <- sprintf(
        "bbox: (%.3f, %.3f)–(%.3f, %.3f)",
        bbox_coordinates[1],
        bbox_coordinates[2],
        bbox_coordinates[3],
        bbox_coordinates[4]
      )
    }
    state$last_correction(paste(c("Saved", event_type, detection_id, image_id, species, bbox_summary), collapse = " | "))
  })

  output$download_detections <- downloadHandler(
    filename = function() {
      paste0(state$selected_camera_name(), "-", format(selected_map_day(input$time_slider), "%Y%m%d"), "-detections.csv")
    },
    content = function(file) {
      write.csv(selected_detection_export(), file, row.names = FALSE)
    }
  )

  output$camera_image_panel <- renderUI({
    images <- selected_camera_images()
    if (nrow(images) == 0) {
      return(div(
        class = "camera-frame camera-frame-empty",
        div(class = "camera-empty-state", "No detections for this camera day.")
      ))
    }
    index <- min(max(state$selected_image_index(), 1), nrow(images))
    # Some JS embedded here in fake "R html". This could be in another template since it jsut references document JS functions getting ID and actions upon them, but it's here becuse the img data needs to be set (src which makes it appear) so it makes sense to have these here.
    frame <- images[index, ]
    annotation_click <- "var button = document.getElementById('open_annotation'); if (button) { button.focus(); button.click(); }"
    div(
      class = "camera-frame",
      div(
        class = "camera-frame-image-wrap",
        tags$img(src = camera_frame_image(frame), alt = paste("Camera frame", frame$image_id), onclick = annotation_click),
        tagList(preview_bbox_tags(frame$image_id, selected_camera_day()$detections))
      ),
      div(
        class = "camera-controls",
        if (index > 1) actionButton("prev_camera_image", NULL, icon = sentinel_icon("chevron-left"), title = "Previous image capture"),
        div(class = "camera-index",
          div(paste("Recorded at", format(frame$timestamp, "%H:%M UTC · %Y-%m-%d", tz = "UTC"))),
          div(class = "camera-meta fw-normal", sprintf("Image %d/%d", index, nrow(images)))
        ),
        if (index < nrow(images)) actionButton("next_camera_image", NULL, icon = sentinel_icon("chevron-right"), title = "Next image capture")
      ),
      uiOutput("camera_editor_button", class = "text-center")
    )
  })

# This loading spinner helps the UI behave more as the user would expect
  output$camera_editor_button <- renderUI({
    req(nrow(selected_camera_images()) > 0)
    actionButton("open_annotation", tagList(
      span(class = "camera-annotation-loading spinner-border spinner-border-sm me-1", `aria-hidden` = "true"),
      "Edit detections"
    ), class = "camera-annotation-button dashboard-primary-button d-inline-flex align-items-center justify-content-center px-3 py-2 rounded-pill text-nowrap fw-bold")
  })

  output$correction_status <- renderUI({
    req(state$last_correction())
    div(class = "correction-status", state$last_correction())
  })

  output$inspector_panel <- renderUI({
    if (is.null(state$selected_camera_name())) return(NULL)
    camera <- selected_camera_record()
    req(nrow(camera) > 0)
    absolutePanel(
      class = "inspector-panel",
      fixed = TRUE,
      top = "50%",
      bottom = "auto",
      left = "50%",
      right = "auto",
      div(class = "box card p-3",
          div(
            class = "inspector-header",
            div(class = "d-flex flex-grow-1 flex-wrap align-items-center gap-2 overflow-hidden",
              div(class = "d-flex align-items-center gap-2 overflow-hidden",
                div(class = "inspector-title", camera$camera_name),
                settings_modal_link("camera_edit_open", sentinel_icon("pencil"), class = "btn inspector-edit flex-shrink-0", title = "Edit camera")
              ),
              div(class = "d-flex flex-wrap align-items-center gap-1",
                span(class = "small", sprintf("%.0f Events", camera$total_activity)),
                span(class = "badge bg-light text-dark fw-normal", sprintf("Prey: %.0f", camera$rodent_activity)),
                span(class = "badge bg-light text-dark fw-normal", sprintf("Predator: %.0f", camera$predator_count)),
                span(class = "badge bg-light text-dark fw-normal", sprintf("Non-target: %.0f", camera$other_count))
              )
            ),
            div(
              class = "inspector-actions align-self-start",
              downloadLink("download_detections", tagList(sentinel_icon("download"), "Data"),
                class = "database-download w-auto px-2 gap-1 rounded-pill", title = "Download detections CSV"),
              actionButton("close_inspector", label = NULL, icon = sentinel_icon("x-lg"), class = "inspector-close", title = "Close")
            )
          ),
          div(class = "position-relative",
            uiOutput("camera_image_panel"),
            div(class = "camera-image-loading text-center py-3", role = "status",
              span(class = "spinner-border", `aria-hidden` = "true"),
              span(class = "visually-hidden", "Loading camera image")
            )
          ),
          uiOutput("correction_status"))
    )
  })
}
