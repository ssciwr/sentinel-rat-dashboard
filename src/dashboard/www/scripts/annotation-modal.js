 /* Uses basic JS, no frameworks, to forward Annotorious annotation events to Shiny.
  *
  * This script runs with ui/templates/annotation_modal.html and relies on it heavily.
  * For example, ui.R fills the select box with species options for correction.
  *
  * This script supports (A) paginating through different detection images by asking Shiny for the next or previous frame
  * and (B) catching changes made with the Annotorious bbox tool, such as when boxes are updated.
  * It also supports deleting an existing bbox and creating new boxes through Annotorious.
  *
  * Yes, it is a bit annoying to have this JS here. It is a compromise. Annotorious already manages
  * the drawing, editing, and styling of boxes, so we only need to manage a basic state model and
  * communicate back to Shiny through SentinelShiny.sendInput. That keeps us from having to write our
  * own box editor, run a separate annotation web server, or adapt Plotly for bbox management.
  */
(function () {
	// Temporary basic state model
  var state = { annotator: null, frame: null, selected: null, annotations: {}, editable: false };
  function byId(id) { return document.getElementById(id); }

  var sendInput = window.SentinelShiny.sendInput;
  
	function speciesOf(annotation) { return annotation.properties && annotation.properties.Species || ''; }
  
	function withSpecies(annotation, species) { return Object.assign({}, annotation, { properties: Object.assign({}, annotation.properties, { Species: species }) }); }
  
  // Claude generated
  // Shiny and state.annotations use box coordinates relative to the image size (0 to 1), like the
  // database; Annotorious uses pixels of the original image. Convert between the two.
  function scaleBoxes(annotations, scaleX, scaleY) {
    return (annotations || []).map(function (annotation) {
      var box = bboxCoordinates(annotation);
      if (!box) return annotation;
      var bounds = { minX: box.x_min * scaleX, minY: box.y_min * scaleY, maxX: box.x_max * scaleX, maxY: box.y_max * scaleY };
      var selector = Object.assign({}, annotation.target.selector, { geometry: Object.assign({}, annotation.target.selector.geometry, {
        x: bounds.minX, y: bounds.minY, w: bounds.maxX - bounds.minX, h: bounds.maxY - bounds.minY, bounds: bounds
      }) });
      return Object.assign({}, annotation, { target: Object.assign({}, annotation.target, { selector: selector }) });
    });
  }
  function toPixels(annotations) {
    var image = byId('annotation_image');
    return scaleBoxes(annotations, image.naturalWidth, image.naturalHeight);
  }
  function toRelative(annotations) {
    var image = byId('annotation_image');
    return scaleBoxes(annotations, 1 / image.naturalWidth, 1 / image.naturalHeight);
  }
  // The box of an annotation from Annotorious, relative to the image size and cut at its edges.
  function relativeBox(annotation) {
    var box = annotation && bboxCoordinates(toRelative([annotation])[0]);
    if (!box) return null;
    Object.keys(box).forEach(function (key) { box[key] = Math.min(Math.max(box[key], 0), 1); });
    return box;
  }

	function save() { if (state.annotator && state.frame) state.annotations[state.frame.image_id] = toRelative(state.annotator.getAnnotations()); }
  function sendDetectionChange(eventType, annotation) {
    save();
    if (!window.Shiny || !state.frame) return;
    sendInput('detection_annotation_changed', {
      event_type: eventType,
      detection_id: annotation ? annotation.id : null,
      bbox: relativeBox(annotation),
      annotations: state.annotations[state.frame.image_id],
      image_id: state.frame.image_id,
      species: annotation ? speciesOf(annotation) : ''
    });
  }

  // This BBOX helper function is AI generated
  function bboxCoordinates(annotation) {
    var geometry = annotation && annotation.target && annotation.target.selector && annotation.target.selector.geometry;
    if (!geometry) return null;
    var bounds = geometry.bounds;
    if (bounds) return { x_min: bounds.minX, y_min: bounds.minY, x_max: bounds.maxX, y_max: bounds.maxY };
    return { x_min: geometry.x, y_min: geometry.y, x_max: geometry.x + geometry.w, y_max: geometry.y + geometry.h };
  }

  function saveMovedBox(annotation) {
    if (!state.editable || !annotation) return;
    var previous = state.annotations[state.frame.image_id].find(function (box) { return box.id === annotation.id; });
    if (!previous) return;
    var before = bboxCoordinates(previous), after = relativeBox(annotation);
    // the conversion to pixels and back can change the last digits of a box that was not moved
    if (before && after && Object.keys(before).some(function (key) { return Math.abs(before[key] - after[key]) > 1e-6; })) {
      sendDetectionChange('bbox_edited', annotation);
    }
  }
  function setSelection(annotations) {
    state.selected = annotations[0] || null;
    byId('annotation_species').value = state.selected ? speciesOf(state.selected) : '';
    byId('annotation_species').disabled = !state.editable || !state.selected;
    byId('annotation_delete').hidden = !state.editable || !state.selected || !state.annotator || !state.annotator.getSelected().length;
    byId('annotation_frame_id').textContent = state.selected
      ? 'Detection ID: ' + state.selected.id
      : 'Image ID: ' + state.frame.image_id;
  }
  function initialise() {
    var image = byId('annotation_image');
    if (!image || !image.complete) return;
    image.parentElement.setAttribute('aria-busy', 'false');
    if (state.annotator || !window.Annotorious || !image.naturalWidth || !state.frame) return;
    var annotator = Annotorious.createImageAnnotator(image, {
      autoSave: state.editable,
      drawingEnabled: state.editable,
      drawingMode: 'drag',
      userSelectAction: state.editable ? 'EDIT' : 'NONE'
    });
    state.annotator = annotator;
    state.annotator.setDrawingTool('rectangle');
    state.annotator.setAnnotations(toPixels(state.annotations[state.frame.image_id] || state.frame.annotations));
    state.annotator.on('selectionChanged', setSelection);
    state.annotator.on('createAnnotation', function (annotation) {
      var next = withSpecies(annotation, byId('annotation_species').value);
      state.annotator.updateAnnotation(next);
      setSelection([next]);
      sendDetectionChange('bbox_created', next);
    });
    state.annotator.on('updateAnnotation', function (annotation) {
      if (state.annotator !== annotator) return;
      setSelection(state.annotator.getSelected());
      saveMovedBox(annotation);
    });
    state.annotator.on('deleteAnnotation', function (annotation) {
      if (state.selected && state.selected.id === annotation.id) setSelection([]);
      sendDetectionChange('bbox_deleted', annotation);
    });
  }
	// Fill the modal's existing HTML elements with the frame Shiny sent.
  function render(payload) {
    var image = byId('annotation_image');
    save();
    if (state.annotator) state.annotator.destroy();
    state.annotator = null;
    state.editable = payload.editable === true;
    state.frame = payload.image;
    state.annotations[state.frame.image_id] = state.frame.annotations || [];
	  // by ID is just getting each element below (HTML IDs not Shiny input$ or output$ IDs)
    byId('annotation_modal').classList.toggle('is-open', payload.open !== false);
    byId('annotation_title').textContent = state.frame.camera_name + ' | ' + state.frame.timestamp;
    setSelection([]);
    byId('annotation_prev').hidden = payload.index <= 1;
    byId('annotation_next').hidden = payload.index >= payload.total;
    image.parentElement.setAttribute('aria-busy', 'true');
    image.onload = image.onerror = initialise;
    image.src = state.frame.image_url;
    if (image.complete) initialise();
  }
	// .selected contains the selected annotation. The species options come from ui.R.
  function updateSpecies() {
    if (!state.annotator || !state.selected) return;
    var next = withSpecies(state.selected, byId('annotation_species').value);
    state.annotator.updateAnnotation(next);
    setSelection([next]);
    sendDetectionChange('species_changed', next);
  }

  function deleteSelected() { if (state.annotator && state.selected) state.annotator.removeAnnotation(state.selected.id); }
  // Change the given annotation image.
	function step(amount) {
    saveMovedBox(state.annotator && state.annotator.getSelected()[0]);
    sendInput('annotation_frame_step', { step: amount, nonce: Date.now() });
  }

  function close() {
    saveMovedBox(state.annotator && state.annotator.getSelected()[0]);
    if (state.annotator) state.annotator.destroy(); state.annotator = null;
    byId('annotation_modal').classList.remove('is-open');
    sendInput('annotation_modal_closed', Date.now());
  }

  // If the user is logged out, open the sign up window when clicking the image/bboxes, else open the camera settings
  function signInForBox(event) {
    if (state.editable || !event.target.closest('.a9s-annotation')) return;
    event.preventDefault();
    event.stopPropagation();
    close();
    bootstrap.Modal.getOrCreateInstance(byId('camera-settings')).show();
  }

  function attach() {
    byId('annotation_image').parentElement.addEventListener('click', signInForBox, true);
    byId('annotation_close').addEventListener('click', close);
    byId('annotation_prev').addEventListener('click', function () { step(-1); });
    byId('annotation_next').addEventListener('click', function () { step(1); });
    // Above is basic pagination
	  byId('annotation_species').addEventListener('change', updateSpecies);
    byId('annotation_delete').addEventListener('click', deleteSelected);
  }

  // restore existing saved annotations (For example, in the case of an error on saving your own edited bbox)
  function restoreAnnotations(payload) {
    state.annotations[payload.image_id] = payload.annotations || [];
    if (!state.frame || state.frame.image_id !== payload.image_id || !state.annotator) return;
    state.annotator.setAnnotations(toPixels(state.annotations[payload.image_id]));
    setSelection([]);
  }
	// Wait for window.Shiny before registering message handlers, retrying every 50ms.
  function register() {
    if (window.Shiny) {
      Shiny.addCustomMessageHandler('open_annotation_modal', render);
      Shiny.addCustomMessageHandler('restore_annotations', restoreAnnotations);
    }
    else window.setTimeout(register, 50);
  }
// Once the page has loaded, attach the listeners for the modal controls.
	document.addEventListener('DOMContentLoaded', attach);
  register();
})();

// Shiny fills the modal template with species options and sends each camera frame, and Annotorious draws and edits the boxes in the browser.
// This script requests adjacent frames, forwards box and species changes through SentinelShiny.sendInput, and restores the last saved boxes when a save fails.
