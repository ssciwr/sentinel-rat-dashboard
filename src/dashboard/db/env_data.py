"""CRUD helpers for the env_variable and env_data tables"""

import os
from typing import Dict
from datetime import datetime

from dashboard.db.crud import CRUDBase

from .data_model import EnvData, EnvVariable

from sqlalchemy.orm import Session
from sqlalchemy import func, select

from .analysis_result import DAY_START


class EnvVariableCRUD(CRUDBase[EnvVariable]):
    """CRUD helper for the env_variable table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(EnvVariable)


# create instance of EnvVariableCRUD to be used in other modules
env_variable_crud = EnvVariableCRUD()


class EnvDataCRUD(CRUDBase[EnvData]):
    """CRUD helper for the env_data table"""

    # inherit all methods from CRUDBase
    def __init__(self):
        super().__init__(EnvData)

    def add_from_csv(
        self,
        session: Session,
        *,
        camera_name: str,
        start_time: datetime,
        column_mapping: Dict[str, str] = {
            "temperature": "temperature",
            "humidity": "humidity",
            "precipitation": "precipitation",
        },
    ):
        """Add data into env_data table from a CSV file.

        The CSV file contains environmental data for a specific camera,
        with data stored for every 10 minutes.

        The readings of each variable for 23/24/25 hours, starting from start_time,
        are aggregated into one row of the env_data table per statistic of the
        variable in the env_variable table (e.g. the mean, min and max of
        temperature), with the number of readings in reading_count.

        column_mapping maps the name of each variable in the env_variable table to
        its column in the CSV, so that the values in the CSV are read properly."""

        # TODO: implement
        return

    def get_camera_env_data(
        self,
        session: Session,
        *,
        camera_id: int,
        start_time: datetime,
        end_time: datetime,
    ):
        """Return environmental data of a camera, within a period of time.

        This period should cover at least one day. Otherwise, the date for the day
        of the start time will be returned."""

        # TODO: implement
        return


# create instance of EnvDataCRUD to be used in other modules
env_data_crud = EnvDataCRUD()
