# Support for inspector tool drawing bbxoes on frames etc

# Where the file of an image can be read, NULL if its path is not known. Images in the watch
# folder are stored with a path relative to it, e.g. "hd-zoo-01/image_20261214T200000Z.jpg";
# the stored_path of a moved image can be absolute.
image_file_path <- function(image_path, watch_folder = Sys.getenv("WATCH_FOLDER_DOCKER", unset = "/data/images")) {
  if (length(image_path) != 1 || is.na(image_path) || !nzchar(image_path)) return(NULL)
  if (startsWith(image_path, "/")) image_path else file.path(watch_folder, image_path)
}

# These are mostly AI generated to iterate through images, render them, render BBOXes, with the rendered bbox positions checked.
camera_frame_image <- function(frame) {
  if ("image_path" %in% names(frame)) {
    image_path <- image_file_path(frame$image_path)
    if (is.null(image_path) || !file.exists(image_path)) return(NULL)
    return(base64enc::dataURI(file = image_path, mime = mime::guess_type(image_path)))
  }
  "camera-placeholder.png"
}

image_annotations <- function(selected_image_id, frame_detections) {
  image_detections <- frame_detections %>% filter(image_id == selected_image_id)
  if (nrow(image_detections) == 0) {
    return(list())
  }
  
  lapply(seq_len(nrow(image_detections)), function(index) {
    detection <- image_detections[index, ]
    # relative to the image size (0 to 1), like in the database; annotation-modal.js
    # converts them to pixels, since only the browser knows the size of the image
    x_min <- as.numeric(detection$x_min)
    y_min <- as.numeric(detection$y_min)
    x_max <- as.numeric(detection$x_max)
    y_max <- as.numeric(detection$y_max)
    
    list(
      id = detection$detection_id,
      bodies = list(list(
        purpose = "classifying",
        value = detection$label
      )),
      target = list(selector = list(
        type = "RECTANGLE",
        geometry = list(
          x = x_min,
          y = y_min,
          w = x_max - x_min,
          h = y_max - y_min,
          bounds = list(
            minX = x_min,
            minY = y_min,
            maxX = x_max,
            maxY = y_max
          )
        )
      )),
      properties = list(
        Species = detection$label,
        confidence = as.numeric(detection$confidence),
        origin = ifelse(detection$origin_type == "human", paste("Human:", detection$origin_name), detection$origin_name),
        status = ifelse(detection$origin_type == "human", "human-detected", "model-detected"),
        origin_type = detection$origin_type,
        origin_name = detection$origin_name
      )
    )
  })
}

preview_bbox_tags <- function(selected_image_id, frame_detections) {
  image_detections <- frame_detections %>% filter(image_id == selected_image_id)
  if (nrow(image_detections) == 0) {
    return(NULL)
  }
  
  lapply(seq_len(nrow(image_detections)), function(index) {
    detection <- image_detections[index, ]
    origin <- ifelse(
      detection$origin_type == "human",
      paste("Human:", detection$origin_name),
      detection$origin_name
    )
    tags$div(
      class = "preview-bbox",
      style = sprintf(
        "left: %.3f%%; top: %.3f%%; width: %.3f%%; height: %.3f%%;",
        detection$x_min * 100,
        detection$y_min * 100,
        (detection$x_max - detection$x_min) * 100,
        (detection$y_max - detection$y_min) * 100
      ),
      tags$span(class = "preview-bbox-label", paste(detection$label, origin, sep = " | "))
    )
  })
}

camera_frame_payload <- function(frame, annotations) {
  list(
    image_id = frame$image_id,
    camera_name = frame$camera_name,
    timestamp = format(frame$timestamp, "%Y-%m-%d %H:%M UTC"),
    image_url = camera_frame_image(frame),
    detection_count = frame$detection_count,
    annotations = annotations
  )
}
