# -*- coding: utf-8 -*-
"""案例、理由、playbook。"""
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import AdsBase
from .types import BigIntPK, JsonB


class OperationCase(AdsBase):
    """一次操作的完整生命周期：识别 → 评估 → 打标 → 审核。"""

    __tablename__ = "operation_case"
    __table_args__ = (UniqueConstraint("change_event_id", name="uq_operation_case_change_event"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    change_event_id: Mapped[int] = mapped_column(BigInteger, index=True)
    customer_id: Mapped[str] = mapped_column(String(32), index=True)
    entity_level: Mapped[str] = mapped_column(String(16))
    entity_id: Mapped[str] = mapped_column(String(64))
    entity_name: Mapped[str | None] = mapped_column(String(255))
    parent_id: Mapped[str | None] = mapped_column(String(64))
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    operation_type_code: Mapped[str] = mapped_column(String(64))
    op_family: Mapped[str] = mapped_column(String(32), default="")
    op_direction: Mapped[str] = mapped_column(String(16), default="")
    change_summary: Mapped[str | None] = mapped_column(Text)
    changed_fields: Mapped[list] = mapped_column(JsonB, default=list)
    has_intraday_changes: Mapped[bool] = mapped_column(Boolean, default=False)

    # 上下文
    lifecycle_stage: Mapped[str | None] = mapped_column(String(16))
    learning_state: Mapped[str | None] = mapped_column(String(16))

    # 效果评估
    before_metrics: Mapped[dict | None] = mapped_column(JsonB)
    after_metrics: Mapped[dict | None] = mapped_column(JsonB)
    control_group: Mapped[dict | None] = mapped_column(JsonB)
    reward_7d: Mapped[float | None] = mapped_column(Numeric(12, 4))
    reward_14d: Mapped[float | None] = mapped_column(Numeric(12, 4))
    reward_28d: Mapped[float | None] = mapped_column(Numeric(12, 4))
    delta_conversions_14d: Mapped[float | None] = mapped_column(Numeric(12, 4))
    delta_cost_14d: Mapped[float | None] = mapped_column(Numeric(14, 4))
    verdict: Mapped[str] = mapped_column(String(16), default="unknown")
    data_maturity_days: Mapped[int | None] = mapped_column(Integer)
    is_mature: Mapped[bool] = mapped_column(Boolean, default=False)

    # 粗打标
    symptoms: Mapped[list] = mapped_column(JsonB, default=list)
    primary_cause: Mapped[str | None] = mapped_column(String(64))
    secondary_causes: Mapped[list] = mapped_column(JsonB, default=list)
    intent_code: Mapped[str | None] = mapped_column(String(64))
    label_confidence: Mapped[float | None] = mapped_column(Numeric(5, 4))
    label_source: Mapped[str | None] = mapped_column(String(20))
    label_version: Mapped[str | None] = mapped_column(String(32))
    prompt_version: Mapped[str | None] = mapped_column(String(32))

    # 审核
    review_status: Mapped[str] = mapped_column(String(24), default="pending")
    review_priority: Mapped[float | None] = mapped_column(Numeric(10, 2))
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    review_note: Mapped[str | None] = mapped_column(Text)

    # mock ground truth（真实接入后为空）
    truth_primary_cause: Mapped[str | None] = mapped_column(String(64))
    truth_intent: Mapped[str | None] = mapped_column(String(64))
    truth_is_good_action: Mapped[bool | None] = mapped_column(Boolean)
    truth_playbook: Mapped[str | None] = mapped_column(String(64))

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class LabelReason(AdsBase):
    """标签理由库：每次人工纠正都沉淀一条结构化理由。"""

    __tablename__ = "label_reason"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(BigInteger, index=True)
    reason_code: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[dict] = mapped_column(JsonB, default=dict)
    free_text: Mapped[str | None] = mapped_column(Text)
    author_type: Mapped[str] = mapped_column(String(16), default="human")  # human | agent | auditor
    created_by: Mapped[str | None] = mapped_column(String(64))
    corrects_reason_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Playbook(AdsBase):
    """可复用的操作经验（分级沉淀）。"""

    __tablename__ = "playbook"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    family: Mapped[str] = mapped_column(String(32))
    direction: Mapped[str | None] = mapped_column(String(16))
    lifecycle_stage: Mapped[str | None] = mapped_column(String(16))
    condition_text: Mapped[str] = mapped_column(Text)
    action_text: Mapped[str] = mapped_column(Text)
    support_cnt: Mapped[int] = mapped_column(Integer, default=0)
    win_cnt: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|active|retired
    source: Mapped[str] = mapped_column(String(16), default="mock")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
