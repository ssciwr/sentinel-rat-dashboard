"""CRUD helpers for the event table"""

from dashboard.db.crud import CRUDBase

from .data_model import Event


class EventCRUD(CRUDBase[Event]):
    """CRUD helper for the event table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(Event)


# create instance of EventCRUD to be used in other modules
event_crud = EventCRUD()
