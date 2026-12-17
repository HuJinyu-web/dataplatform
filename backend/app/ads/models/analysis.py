# -*- coding: utf-8 -*-
"""ads 域 ORM 模型 · 分析会话 / 产品分析审核 / 会议资料。"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import AdsBase
from .types import BigIntPK, JsonB


class AnalysisSession(AdsBase):
    """一条 = 一次广告分析记录（投手与 AI 助手日常对话 / 周会纪要）。"""

    __tablename__ = "analysis_session"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    session_type: Mapped[str] = mapped_column(String(16), index=True)  # daily_chat | weekly_meeting
    title: Mapped[str] = mapped_column(String(255))
    sku: Mapped[str] = mapped_column(String(64), index=True)
    product_name: Mapped[str] = mapped_column(String(255), default="")
    account_id: Mapped[str] = mapped_column(String(32), index=True)
    account_name: Mapped[str] = mapped_column(String(128), default="")
    participants: Mapped[list] = mapped_column(JsonB, default=list)
    analysis_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | reviewed
    conclusion: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JsonB, default=list)
    refs_count: Mapped[int] = mapped_column(Integer, default=0)
    message_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AnalysisMessage(AdsBase):
    __tablename__ = "analysis_message"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(BigIntPK, index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    role: Mapped[str] = mapped_column(String(16), default="assistant")  # advertiser | manager | analyst | assistant | system
    speaker: Mapped[str] = mapped_column(String(64), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    refs: Mapped[dict] = mapped_column(JsonB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ProductAnalysis(AdsBase):
    """一条 = 一个产品的周期广告分析结论，是人工审核对象。"""

    __tablename__ = "product_analysis"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(64), index=True)
    product_name: Mapped[str] = mapped_column(String(255), default="")
    category: Mapped[str] = mapped_column(String(64), default="")
    account_id: Mapped[str] = mapped_column(String(32), index=True)
    account_name: Mapped[str] = mapped_column(String(128), default="")
    campaign_id: Mapped[str] = mapped_column(String(64), default="")
    campaign_name: Mapped[str] = mapped_column(String(255), default="")
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    generated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    generator: Mapped[str] = mapped_column(String(16), default="rule")  # rule | llm
    version: Mapped[str] = mapped_column(String(32), default="analysis_v1")
    summary: Mapped[str] = mapped_column(Text, default="")
    diagnosis: Mapped[list] = mapped_column(JsonB, default=list)
    metrics_snapshot: Mapped[dict] = mapped_column(JsonB, default=dict)
    recommendations: Mapped[list] = mapped_column(JsonB, default=list)
    confidence: Mapped[float | None] = mapped_column(Numeric(6, 4))
    cited_session_ids: Mapped[list] = mapped_column(JsonB, default=list)
    cited_case_ids: Mapped[list] = mapped_column(JsonB, default=list)
    # ---- 人工审核 ----
    review_status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | approved | rejected | partial
    correctness: Mapped[str | None] = mapped_column(String(16))  # correct | partial | wrong
    value_rating: Mapped[str | None] = mapped_column(String(16))  # high | medium | low | none
    reason_code: Mapped[str | None] = mapped_column(String(64))
    comment: Mapped[str | None] = mapped_column(Text)
    reviewer: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class MeetingRecord(AdsBase):
    """资料库里的会议记录（上传的原始文本 + 解析摘要）。"""

    __tablename__ = "meeting_record"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    file_name: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255), default="")
    sku: Mapped[str | None] = mapped_column(String(64), index=True)
    account_id: Mapped[str | None] = mapped_column(String(32))
    meeting_date: Mapped[date | None] = mapped_column(Date)
    participants: Mapped[str | None] = mapped_column(String(255))
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    content_type: Mapped[str] = mapped_column(String(64), default="text/plain")
    text_content: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    uploaded_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
