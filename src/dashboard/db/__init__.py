from .analysis_day import analysis_day_crud
from .analysis_result import daily_analysis_result_crud
from .app_user import app_user_crud
from .camera import camera_crud, camera_location_history_crud
from .classification import classification_correction_crud, classification_crud
from .detection import detection_correction_crud, detection_crud
from .env_data import env_data_crud, env_variable_crud
from .event import event_crud
from .habitat import field_crud, habitat_event_crud, habitat_event_type_crud
from .image import image_crud
from .ml_model import ml_model_crud
from .taxonomy import taxonomy_crud

__all__ = [
    "analysis_day_crud",
    "app_user_crud",
    "camera_crud",
    "camera_location_history_crud",
    "classification_correction_crud",
    "classification_crud",
    "daily_analysis_result_crud",
    "detection_correction_crud",
    "detection_crud",
    "env_data_crud",
    "env_variable_crud",
    "event_crud",
    "field_crud",
    "habitat_event_crud",
    "habitat_event_type_crud",
    "image_crud",
    "ml_model_crud",
    "taxonomy_crud",
]
