"""CRUD helpers for the analysis_day table"""

from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from dashboard.db.crud import CRUDBase

from .data_model import AnalysisDay, DailyAnalysisResult, Event


class AnalysisDayCRUD(CRUDBase[AnalysisDay]):
    """CRUD helper for the analysis_day table"""

    def __init__(self):
        super().__init__(AnalysisDay)

    def get_by_start(
        self, session: Session, start_time: datetime, camera_id: int | None = None
    ) -> list[AnalysisDay]:
        """Return the analysis days that start at start_time, of camera_id if given,
        ordered by camera."""

        statement = select(AnalysisDay).where(AnalysisDay.start_time == start_time)
        if camera_id is not None:
            statement = statement.where(AnalysisDay.camera_id == camera_id)
        statement = statement.order_by(AnalysisDay.camera_id).execution_options(
            populate_existing=True
        )
        return list(session.scalars(statement).all())

    def clear_results(self, session: Session, analysis_day_id: int) -> None:
        """Delete the events and daily_analysis_result rows of an analysis day,
        keeping the day itself. Does not commit."""

        session.execute(
            delete(DailyAnalysisResult).where(
                DailyAnalysisResult.analysis_day_id == analysis_day_id
            )
        )
        session.execute(delete(Event).where(Event.analysis_day_id == analysis_day_id))


# create instance of AnalysisDayCRUD to be used in other modules
analysis_day_crud = AnalysisDayCRUD()
