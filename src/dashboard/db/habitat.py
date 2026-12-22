"""CRUD helpers for the field, habitat_event_type and habitat_event tables"""

from dashboard.db.crud import CRUDBase

from .data_model import Field, HabitatEvent, HabitatEventType


class FieldCRUD(CRUDBase[Field]):
    """CRUD helper for the field table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(Field)


# create instance of FieldCRUD to be used in other modules
field_crud = FieldCRUD()


class HabitatEventTypeCRUD(CRUDBase[HabitatEventType]):
    """CRUD helper for the habitat_event_type table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(HabitatEventType)


# create instance of HabitatEventTypeCRUD to be used in other modules
habitat_event_type_crud = HabitatEventTypeCRUD()


class HabitatEventCRUD(CRUDBase[HabitatEvent]):
    """CRUD helper for the habitat_event table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(HabitatEvent)


# create instance of HabitatEventCRUD to be used in other modules
habitat_event_crud = HabitatEventCRUD()
