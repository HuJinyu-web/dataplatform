# -*- coding: utf-8 -*-
"""维度与上下文：账户、产品、目标设定、操作类型、context_fact。"""
from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import AdsBase
from .types import BigIntPK, JsonB


class DimAccount(AdsBase):
    __tablename__ = "dim_account"

    customer_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    currency_code: Mapped[str] = mapped_column(String(8), default="USD")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")


class DimProduct(AdsBase):
    __tablename__ = "dim_product"

    sku: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(64), default="")
    launch_date: Mapped[date] = mapped_column(Date)
    price: Mapped[float] = mapped_column(Numeric(14, 2))
    cost: Mapped[float] = mapped_column(Numeric(14, 2))
    gross_margin: Mapped[float] = mapped_column(Numeric(6, 4))
    breakeven_roas: Mapped[float] = mapped_column(Numeric(10, 4))
    lifecycle_stage: Mapped[str | None] = mapped_column(String(16))
    lifecycle_updated_at: Mapped[datetime | None] = mapped_column(DateTime)


class DimTargetSetting(AdsBase):
    """目标设定（时间版本化）。

    判断「ROAS 低于目标」必须用当时生效的目标值，所以任何调整都新增一行、不覆盖历史。
    """

    __tablename__ = "dim_target_setting"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(32), index=True)
    scope_level: Mapped[str] = mapped_column(String(16))  # account | campaign | sku
    scope_id: Mapped[str] = mapped_column(String(64))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    target_cpa: Mapped[float | None] = mapped_column(Numeric(12, 4))
    target_roas: Mapped[float | None] = mapped_column(Numeric(10, 4))
    target_tacos: Mapped[float | None] = mapped_column(Numeric(8, 4))
    max_budget_micros: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # manual | formula
    formula_code: Mapped[str | None] = mapped_column(String(64))
    set_by: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DimOperationType(AdsBase):
    __tablename__ = "dim_operation_type"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    family: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str] = mapped_column(String(16))  # increase|decrease|add|remove|on|off|change
    level: Mapped[str] = mapped_column(String(16))  # campaign|ad_group|ad|keyword|account
    label: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(Text)


class ContextFact(AdsBase):
    """问题补充：大促 / 断货 / 竞品 / 毛利变动 / 其它。"""

    __tablename__ = "context_fact"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(32), index=True)
    fact_type: Mapped[str] = mapped_column(String(32))  # promo|stockout|competitor|margin_change|other
    entity_level: Mapped[str] = mapped_column(String(16), default="account")
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    value_num: Mapped[float | None] = mapped_column(Numeric(14, 4))
    description: Mapped[str] = mapped_column(Text, default="")
    extra: Mapped[dict] = mapped_column(JsonB, default=dict)
    source: Mapped[str] = mapped_column(String(32), default="manual")  # manual|mock|system
    created_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
