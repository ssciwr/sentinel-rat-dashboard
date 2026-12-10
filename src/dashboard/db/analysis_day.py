"""CRUD helpers for the analysis_day table"""

from dashboard.db.crud import CRUDBase

from .data_model import AnalysisDay


class AnalysisDayCRUD(CRUDBase[AnalysisDay]):
    """CRUD helper for the analysis_day table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(AnalysisDay)


# create instance of AnalysisDayCRUD to be used in other modules
analysis_day_crud = AnalysisDayCRUD()
