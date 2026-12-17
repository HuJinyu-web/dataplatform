#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P8 现场演示脚本：概览 → 待审队列 → 单案详情 → 三 Agent + 7 闸门（影子）→ 学习曲线。

用法（在 backend 目录，先跑过 demo_prep.py）:
    uv run python scripts/ads/live_demo_run.py
    uv run python scripts/ads/live_demo_run.py --case-id 123
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ads.models import AgentProposal, OperationCase  # noqa: E402
from app.ads.services import evalkit  # noqa: E402
from app.ads.services.agents import run_agents  # noqa: E402
from app.config import get_settings  # noqa: E402


def _p(title: str) -> None:
    print("\n" + "=" * 8 + " " + title + " " + "=" * 8)


def main() -> None:
    parser = argparse.ArgumentParser(description="ads 决策中台现场演示")
    parser.add_argument("--case-id", type=int, default=None)
    args = parser.parse_args()

    engine = create_engine(get_settings().database_url, pool_pre_ping=True)
    with Session(engine) as session:
        total = session.scalar(select(func.count()).select_from(OperationCase)) or 0
        _p("1. 概览")
        verdicts = dict(session.execute(select(OperationCase.verdict, func.count()).group_by(OperationCase.verdict)).all())
        review = dict(session.execute(select(OperationCase.review_status, func.count()).group_by(OperationCase.review_status)).all())
        sources = dict(session.execute(select(OperationCase.label_source, func.count()).group_by(OperationCase.label_source)).all())
        print(json.dumps({"total_cases": total, "verdicts": verdicts, "review_status": review, "label_sources": sources}, ensure_ascii=False, indent=2))

        _p("2. 待审队列 Top3（按 priority 降序）")
        queue = session.execute(
            select(OperationCase)
            .where(OperationCase.review_status == "pending")
            .order_by(OperationCase.review_priority.desc(), OperationCase.stat_date.desc())
            .limit(3)
        ).scalars().all()
        for c in queue:
            print(f"- case#{c.id} {c.stat_date} [{c.entity_level}] {c.entity_name or c.entity_id} | {c.operation_type_code} | cause={c.primary_cause} conf={float(c.label_confidence or 0):.2f} | verdict={c.verdict} | priority={c.review_priority}")

        _p("3. 案例详情")
        if args.case_id:
            case = session.get(OperationCase, args.case_id)
        elif queue:
            case = queue[0]
        else:
            case = session.execute(select(OperationCase).order_by(OperationCase.id.desc()).limit(1)).scalars().first()
        if case is None:
            print("没有 case，先跑 demo_prep.py")
            return
        b14 = (case.before_metrics or {}).get("14") or {}
        a14 = (case.after_metrics or {}).get("14") or {}
        print(json.dumps({
            "id": case.id, "stat_date": str(case.stat_date), "entity": f"{case.entity_level}/{case.entity_id}",
            "entity_name": case.entity_name, "operation": case.operation_type_code, "change_summary": case.change_summary,
            "lifecycle_stage": case.lifecycle_stage, "learning_state": case.learning_state,
            "symptoms": case.symptoms, "primary_cause": case.primary_cause, "intent_code": case.intent_code,
            "label_source": case.label_source, "label_confidence": float(case.label_confidence or 0),
            "verdict": case.verdict, "reward_14d": float(case.reward_14d) if case.reward_14d is not None else None,
            "before_14d": b14, "after_14d": a14,
            "truth": {"cause": case.truth_primary_cause, "intent": case.truth_intent, "is_good_action": case.truth_is_good_action},
        }, ensure_ascii=False, indent=2))

        _p("4. 三 Agent 提案 + 7 条闸门（影子模式）")
        run_agents(session, case_ids=[case.id], rebuild=True)
        proposal = session.execute(
            select(AgentProposal).where(AgentProposal.case_id == case.id).order_by(AgentProposal.id.desc()).limit(1)
        ).scalars().first()
        if proposal is not None:
            print(json.dumps({
                "proposal_id": proposal.id, "status": proposal.status,
                "action": proposal.action, "diagnosis": proposal.diagnosis,
                "confidence": float(proposal.confidence or 0),
                "missing_info": proposal.missing_info,
                "gate_result": proposal.gate_result,
            }, ensure_ascii=False, indent=2))

        _p("5. 学习曲线（golden set，4 指标）")
        curves = evalkit.get_curves(session)["rounds"]
        for r in curves:
            m = r["metrics"]
            print(f"round {r['round_no']}: acc={m.get('accuracy')} precision={m.get('precision')} recall={m.get('recall')} f1={m.get('f1')}")
        if not curves:
            print("尚无曲线数据，请运行 run_pipeline.py --stage eval,curve")


if __name__ == "__main__":
    main()
