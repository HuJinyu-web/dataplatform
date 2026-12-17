# -*- coding: utf-8 -*-
"""Agent 提案、评测集/评测运行、缓存与流水线运行记录。"""
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import AdsBase
from .types import BigIntPK, JsonB


class AgentProposal(AdsBase):
    __tablename__ = "agent_proposal"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(BigInteger, index=True)
    agent_version: Mapped[str] = mapped_column(String(32), default="v1")
    action: Mapped[dict] = mapped_column(JsonB, default=dict)
    diagnosis: Mapped[dict] = mapped_column(JsonB, default=dict)
    evidence: Mapped[list] = mapped_column(JsonB, default=list)
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 4))
    missing_info: Mapped[list] = mapped_column(JsonB, default=list)
    gate_result: Mapped[dict | None] = mapped_column(JsonB)
    status: Mapped[str] = mapped_column(String(24), default="proposed")
    feedback_decision: Mapped[str | None] = mapped_column(String(16))
    human_reason_code: Mapped[str | None] = mapped_column(String(64))
    human_reason_text: Mapped[str | None] = mapped_column(Text)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class EvalSet(AdsBase):
    __tablename__ = "eval_set"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(32), default="golden")
    sample_size: Mapped[int] = mapped_column(Integer, default=0)
    frozen: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class EvalCase(AdsBase):
    __tablename__ = "eval_case"
    __table_args__ = (UniqueConstraint("set_id", "case_id", name="uq_eval_case_set_case"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    set_id: Mapped[int] = mapped_column(BigInteger, index=True)
    case_id: Mapped[int] = mapped_column(BigInteger, index=True)


class EvalRun(AdsBase):
    __tablename__ = "eval_run"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    round_no: Mapped[int] = mapped_column(Integer)
    label_version: Mapped[str | None] = mapped_column(String(32))
    ruleset_version: Mapped[str | None] = mapped_column(String(32))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    as_of: Mapped[date | None] = mapped_column(Date)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    meta: Mapped[dict] = mapped_column(JsonB, default=dict)


class EvalResult(AdsBase):
    __tablename__ = "eval_result"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(BigInteger, index=True)
    metric: Mapped[str] = mapped_column(String(48))
    value: Mapped[float] = mapped_column(Numeric(14, 6))
    meta: Mapped[dict] = mapped_column(JsonB, default=dict)


class LabelCache(AdsBase):
    __tablename__ = "label_cache"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    cache_key: Mapped[str] = mapped_column(String(96), unique=True)
    payload: Mapped[dict] = mapped_column(JsonB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PipelineRun(AdsBase):
    __tablename__ = "pipeline_run"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    stage: Mapped[str] = mapped_column(String(32), index=True)
    params: Mapped[dict] = mapped_column(JsonB, default=dict)
    stats: Mapped[dict] = mapped_column(JsonB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    error: Mapped[str | None] = mapped_column(Text)
