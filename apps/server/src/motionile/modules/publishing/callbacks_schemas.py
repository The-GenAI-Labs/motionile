from datetime import datetime
from typing import Literal

from pydantic import Field

from motionile.core.schemas import ResponseModel


class DeauthorizationReceipt(ResponseModel):
    status: Literal["processed"] = "processed"


class DeletionReceiptView(ResponseModel):
    url: str = Field(description="Public page that shows the status of the deletion request")
    confirmation_code: str = Field(alias="confirmation_code")


class DeletionStatusView(ResponseModel):
    confirmation_code: str
    status: Literal["completed"]
    source: Literal["meta", "threads"]
    accounts_removed: int = Field(ge=0)
    completed_at: datetime
