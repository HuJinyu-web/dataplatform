#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""ads 决策中台流水线 CLI。

用法（在 backend 目录）:
    uv run python scripts/ads/run_pipeline.py --stage all
    uv run python scripts/ads/run_pipeline.py --stage normalize,snapshot,oplog
可选 stage: normalize | snapshot | oplog | evaluate | classify | review | agents | eval | curve | all
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ads.models import (  # noqa: E402
    FactPerformanceDaily,
    PipelineRun,
)
from app.ads.services import classifier, effect, evalkit, oplog, review, snapshot  # noqa: E402
from app.ads.services.agents import run_agents  # noqa: E402
from app.ads.services.loaders import bulk_insert, iter_jsonl, parse_date  # noqa: E402
from app.config import get_settings  # noqa: E402

DEFAULT_SOURCE = BACKEND_DIR.parent / "mock_data" / "source"
ALL_STAGES = ["normalize", "snapshot", "oplog", "evaluate", "classify", "review", "agents", "eval", "curve"]


def stage_normalize(session: Session, source_dir: Path, **_) -> dict[str, Any]:
    session.execute(delete(FactPerformanceDaily))
    rows = []
    for r in iter_jsonl(source_dir / "performance_daily.jsonl"):
        rows.append(
            {
                "stat_date": parse_date(r["stat_date"]),
                "customer_id": r["customer_id"],
                "entity_level": r["entity_level"],
                "entity_id": r["entity_id"],
                "impressions": int(r.get("impressions") or 0),
                "clicks": int(r.get("clicks") or 0),
                "cost_micros": int(r.get("cost_micros") or 0),
                "conversions": r.get("conversions") or 0,
                "conversions_value": r.get("conversions_value") or 0,
                "search_impression_share": r.get("search_impression_share"),
                "search_budget_lost_is": r.get("search_budget_lost_is"),
                "search_rank_lost_is": r.get("search_rank_lost_is"),
            }
        )
    n = bulk_insert(session, FactPerformanceDaily, rows) if rows else 0
    session.commit()
    return {"fact_performance_daily": n}


def stage_snapshot(session: Session, source_dir: Path, **_) -> dict[str, Any]:
    n = snapshot.load_snapshot_rows(session, source_dir, reset=True)
    res = snapshot.build_snapshot_diff_events(session, reset=True)
    return {"snapshot_rows": n, **res}


def stage_oplog(session: Session, source_dir: Path, **_) -> dict[str, Any]:
    return oplog.rebuild_change_events_and_cases(session, source_dir)


def stage_evaluate(session: Session, as_of: date | None = None, **_) -> dict[str, Any]:
    return effect.evaluate_all_cases(session, as_of=as_of)


def stage_classify(session: Session, use_llm: bool = False, **_) -> dict[str, Any]:
    return classifier.classify_all(session, use_llm=use_llm)


def stage_review(session: Session, **_) -> dict[str, Any]:
    return review.route_all(session)


def stage_agents(session: Session, **_) -> dict[str, Any]:
    return run_agents(session, rebuild=True)


def stage_eval(session: Session, **_) -> dict[str, Any]:
    from app.ads.services.playbooks import ensure_playbooks

    res = evalkit.build_golden_set(session, force=True)
    res["playbooks"] = ensure_playbooks(session)
    return res


def stage_curve(session: Session, rounds: int = 6, **_) -> dict[str, Any]:
    evalkit.build_golden_set(session)
    curves = evalkit.run_learning_curve(session, rounds=rounds)
    return {"rounds": len(curves), "last": curves[-1] if curves else None, "curve": curves}


STAGE_FUNCS: dict[str, Callable[..., dict[str, Any]]] = {
    "normalize": stage_normalize,
    "snapshot": stage_snapshot,
    "oplog": stage_oplog,
    "evaluate": stage_evaluate,
    "classify": stage_classify,
    "review": stage_review,
    "agents": stage_agents,
    "eval": stage_eval,
    "curve": stage_curve,
}


def _jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Path):
        return str(v)
    return v


def run_stage(session: Session, stage: str, **kwargs: Any) -> dict[str, Any]:
    params = {k: _jsonable(v) for k, v in kwargs.items() if k != "session"}
    rec = PipelineRun(stage=stage, params=params, stats={}, status="running")
    session.add(rec)
    session.commit()
    started = datetime.now()
    try:
        stats = STAGE_FUNCS[stage](session, **kwargs)
        rec.status = "done"
        rec.stats = json.loads(json.dumps(stats, default=str))
        rec.finished_at = datetime.now()
        session.commit()
        return stats
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        rec = session.get(PipelineRun, rec.id)
        if rec is not None:
            rec.status = "failed"
            rec.error = f"{type(exc).__name__}: {exc}"
            rec.finished_at = datetime.now()
            session.commit()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="ads 决策中台流水线")
    parser.add_argument("--stage", type=str, default="all", help="逗号分隔的 stage 或 all")
    parser.add_argument("--source", type=str, default=str(DEFAULT_SOURCE))
    parser.add_argument("--as-of", type=str, default=None, help="评估 as-of 日期 YYYY-MM-DD")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--use-llm", action="store_true", help="分类时启用 LLM（需配置 API Key；否则规则化运行）")
    args = parser.parse_args()

    stages = ALL_STAGES if args.stage == "all" else [s.strip() for s in args.stage.split(",") if s.strip()]
    for s in stages:
        if s not in STAGE_FUNCS:
            print(f"[ERROR] unknown stage: {s}", file=sys.stderr)
            sys.exit(2)

    engine = create_engine(get_settings().database_url, pool_pre_ping=True)
    source_dir = Path(args.source)
    as_of = date.fromisoformat(args.as_of) if args.as_of else None

    results: dict[str, Any] = {}
    with Session(engine) as session:
        for s in stages:
            kwargs: dict[str, Any] = {"source_dir": source_dir, "rounds": args.rounds, "use_llm": args.use_llm}
            if s == "evaluate" and as_of is not None:
                kwargs["as_of"] = as_of
            try:
                results[s] = run_stage(session, s, **kwargs)
            except Exception as exc:  # noqa: BLE001
                print(json.dumps({"stage": s, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
                raise
    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
