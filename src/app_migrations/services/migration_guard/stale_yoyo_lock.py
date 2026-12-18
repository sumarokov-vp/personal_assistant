from datetime import datetime

from pydantic import BaseModel


class StaleYoyoLock(BaseModel):
    locked: int
    ctime: datetime | None
    pid: int
