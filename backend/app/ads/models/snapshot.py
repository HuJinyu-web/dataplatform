# -*- coding: utf-8 -*-
"""快照与绩效事实表。"""
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import AdsBase
from .types import BigIntPK, JsonB


class SnapshotEntityDaily(AdsBase):
    """每天每个实体的状态快照。永久保留，是训练集里的 state。"""

    __tablename__ = "snapshot_entity_daily"
    __table_args__ = (
        UniqueConstraint(
            "stat_date", "customer_id", "entity_level", "entity_id", name="uq_snapshot_entity_daily"
        ),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    customer_id: Mapped[str] = mapped_column(String(32))
    entity_level: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(64))
    parent_id: Mapped[str | None] = mapped_column(String(64))
    entity_name: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str | None] = mapped_column(String(16))
    attrs: Mapped[dict] = mapped_column(JsonB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class FactPerformanceDaily(AdsBase):
    """实体-日绩效指标。"""

    __tablename__ = "fact_performance_daily"
    __table_args__ = (
        UniqueConstraint(
            "stat_date", "customer_id", "entity_level", "entity_id", name="uq_fact_performance_daily"
        ),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    customer_id: Mapped[str] = mapped_column(String(32))
    entity_level: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(64))
    impressions: Mapped[int] = mapped_column(BigInteger, default=0)
    clicks: Mapped[int] = mapped_column(BigInteger, default=0)
    cost_micros: Mapped[int] = mapped_column(BigInteger, default=0)
    conversions: Mapped[float] = mapped_column(Numeric(14, 4), default=0)
    conversions_value: Mapped[float] = mapped_column(Numeric(14, 4), default=0)
    search_impression_share: Mapped[float | None] = mapped_column(Numeric(8, 4))
    search_budget_lost_is: Mapped[float | None] = mapped_column(Numeric(8, 4))
    search_rank_lost_is: Mapped[float | None] = mapped_column(Numeric(8, 4))


class FactProductDaily(AdsBase):
    """SKU-日销售事实（用于生命周期判定）。"""

    __tablename__ = "fact_product_daily"
    __table_args__ = (UniqueConstraint("stat_date", "sku", name="uq_fact_product_daily"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    sku: Mapped[str] = mapped_column(String(64), index=True)
    orders: Mapped[int] = mapped_column(BigInteger, default=0)
    units: Mapped[int] = mapped_column(BigInteger, default=0)
    revenue: Mapped[float] = mapped_column(Numeric(14, 2), default=0)

