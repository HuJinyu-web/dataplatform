# -*- coding: utf-8 -*-
"""ODS：操作事件（snapshot diff 与 api change_event 的合并池）。"""
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import AdsBase
from .types import BigIntPK, JsonB


class OdsChangeEvent(AdsBase):
    __tablename__ = "ods_change_event"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    dedupe_key: Mapped[str] = mapped_column(String(96), unique=True)
    source: Mapped[str] = mapped_column(String(24))  # snapshot_diff | api_change_event
    customer_id: Mapped[str] = mapped_column(String(32), index=True)
    entity_level: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(64))
    parent_id: Mapped[str | None] = mapped_column(String(64))
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime)
    operation_type_code: Mapped[str] = mapped_column(String(64))
    changed_fields: Mapped[list] = mapped_column(JsonB, default=list)
    has_intraday_changes: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
