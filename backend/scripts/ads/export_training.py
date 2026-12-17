#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""阶段 5：把审核过的案例导出为未来微调数据集（JSONL，审核标签 + 结构化理由）。

每条记录：case 基础信息 + 审核后根因/意图 + 最新 LabelReason（code+evidence+free_text）
+ 前后窗口指标 + reward/verdict（供 SFT / DPO / 评测集复用）。

用法（在 backend 目录）：
    uv run python scripts/ads/export_training.py --out mock_data/training/exported/reviewed_cases.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ads.models import LabelReason, OperationCase
from app.config import get_settings


def _jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def export(out: Path, statuses: tuple[str, ...] = ("approved", "modified", "auto_approved")) -> dict[str, Any]:
    engine = create_engine(get_settings().database_url, pool_pre_ping=True)
    with Session(engine) as session:
        cases = session.execute(
            select(OperationCase).where(OperationCase.review_status.in_(statuses))
        ).scalars().all()

        out_rows: list[dict[str, Any]] = []
        by_label_source: dict[str, int] = {}
        by_decision: dict[str, int] = {}
        with_reason = 0

        for c in cases:
            reason = session.execute(
                select(LabelReason)
                .where(LabelReason.case_id == c.id)
                .order_by(LabelReason.id.desc())
                .limit(1)
            ).scalars().first()
            reason_payload = None
            if reason:
                reason_payload = {
                    "reason_code": reason.reason_code,
                    "evidence": reason.evidence,
                    "free_text": reason.free_text,
                    "author_type": reason.author_type,
                    "created_by": reason.created_by,
                }
                with_reason += 1

            record = {
                "case_id": c.id,
                "stat_date": _jsonable(c.stat_date),
                "customer_id": c.customer_id,
                "entity_level": c.entity_level,
                "entity_id": c.entity_id,
                "entity_name": c.entity_name,
                "operation_type_code": c.operation_type_code,
                "change_summary": c.change_summary,
                "lifecycle_stage": c.lifecycle_stage,
                "data_maturity_days": c.data_maturity_days,
                "is_mature": c.is_mature,
                "before_metrics": c.before_metrics,
                "after_metrics": c.after_metrics,
                "verdict": c.verdict,
                "reward_14d": float(c.reward_14d) if c.reward_14d is not None else None,
                "review_status": c.review_status,
                "reviewed_by": c.reviewed_by,
                # 训练的可用性：被驳回的标注不进 SFT，但保留为负样本/复盘素材
                "usable_for_training": c.review_status in ("approved", "modified"),
                "label": {
                    "primary_cause": c.primary_cause,
                    "secondary_causes": c.secondary_causes or [],
                    "intent_code": c.intent_code,
                    "label_confidence": float(c.label_confidence) if c.label_confidence is not None else None,
                    "label_source": c.label_source,
                },
                "reason": reason_payload,
                # ground truth（mock 环境下保留，用于评测/复盘；真实接入后应置空）
                "truth": {
                    "primary_cause": c.truth_primary_cause,
                    "intent": c.truth_intent,
                    "is_good_action": c.truth_is_good_action,
                },
            }
            out_rows.append(record)
            by_label_source[c.label_source] = by_label_source.get(c.label_source, 0) + 1
            by_decision[c.review_status] = by_decision.get(c.review_status, 0) + 1

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for row in out_rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    return {
        "exported": len(out_rows),
        "with_reason": with_reason,
        "by_label_source": by_label_source,
        "by_review_status": by_decision,
        "path": str(out),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="导出 reviewed cases 作为微调数据集")
    parser.add_argument("--out", type=str, default=str(Path(__file__).resolve().parents[2] / "mock_data" / "training" / "exported" / "reviewed_cases.jsonl"))
    parser.add_argument("--statuses", type=str, default="approved,modified,auto_approved", help="导出的审核状态，逗号分隔")
    args = parser.parse_args()
    statuses = tuple(s.strip() for s in args.statuses.split(",") if s.strip())
    print(export(Path(args.out), statuses=statuses))


if __name__ == "__main__":
    main()
