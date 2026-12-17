# -*- coding: utf-8 -*-
"""P6 评测：golden set、4 指标（accuracy / precision / recall / f1，macro）、6 轮学习曲线。"""
from __future__ import annotations

import random
from datetime import date, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ads.models import EvalCase, EvalResult, EvalRun, EvalSet, OperationCase

from . import classifier, learning

EVAL_SET_SEED = 20261217
METRICS = ("accuracy", "precision", "recall", "f1")


def compute_metrics(pairs: list[tuple[str, str]]) -> dict[str, float]:
    n = len(pairs)
    if n == 0:
        return {m: 0.0 for m in METRICS}
    accuracy = sum(1 for t, p in pairs if t == p) / n
    labels = sorted({t for t, _ in pairs} | {p for _, p in pairs})
    precs: list[float] = []
    recs: list[float] = []
    f1s: list[float] = []
    for lab in labels:
        tp = sum(1 for t, p in pairs if t == lab and p == lab)
        fp = sum(1 for t, p in pairs if t != lab and p == lab)
        fn = sum(1 for t, p in pairs if t == lab and p != lab)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        precs.append(prec)
        recs.append(rec)
        f1s.append(f1)
    return {
        "accuracy": round(accuracy, 6),
        "precision": round(sum(precs) / len(precs), 6),
        "recall": round(sum(recs) / len(recs), 6),
        "f1": round(sum(f1s) / len(f1s), 6),
    }


def build_golden_set(
    session: Session,
    *,
    name: str = "golden_v1",
    sample_size: int = 60,
    seed: int = EVAL_SET_SEED,
    force: bool = False,
) -> dict[str, Any]:
    existing = session.execute(select(EvalSet).where(EvalSet.kind == "golden").order_by(EvalSet.id)).scalars().first()
    if existing and not force:
        n = session.execute(select(EvalCase).where(EvalCase.set_id == existing.id)).scalars().all()
        return {"set_id": existing.id, "name": existing.name, "sample_size": len(n), "reused": True}
    if force:
        # operation_case 重建后旧 case_id 会失效，golden set 必须跟着重建
        session.execute(delete(EvalResult))
        session.execute(delete(EvalRun))
        session.execute(delete(EvalCase))
        session.execute(delete(EvalSet))
        session.commit()

    cases = [
        c for c in session.execute(
            select(OperationCase).where(OperationCase.truth_primary_cause.is_not(None))
        ).scalars().all()
        if c.before_metrics and c.stat_date
    ]
    rng = random.Random(seed)
    rng.shuffle(cases)
    chosen = cases[:sample_size]
    es = EvalSet(name=name, kind="golden", sample_size=len(chosen), frozen=True)
    session.add(es)
    session.flush()
    for c in chosen:
        session.add(EvalCase(set_id=es.id, case_id=c.id))
    session.commit()
    return {"set_id": es.id, "name": es.name, "sample_size": len(chosen), "reused": False}


def golden_set_id(session: Session) -> int | None:
    es = session.execute(select(EvalSet).where(EvalSet.kind == "golden").order_by(EvalSet.id)).scalars().first()
    return es.id if es else None


def golden_pairs(session: Session, set_id: int) -> list[tuple[str, str]]:
    rows = session.execute(
        select(OperationCase.truth_primary_cause, OperationCase.primary_cause)
        .join(EvalCase, EvalCase.case_id == OperationCase.id)
        .where(EvalCase.set_id == set_id)
    ).all()
    return [(t or "", p or "") for t, p in rows]


def evaluate_round(
    session: Session,
    *,
    round_no: int,
    label_version: str | None = None,
    set_id: int | None = None,
) -> dict[str, Any]:
    sid = set_id or golden_set_id(session)
    if sid is None:
        raise RuntimeError("golden set 未创建，先调用 build_golden_set")
    pairs = golden_pairs(session, sid)
    metrics = compute_metrics(pairs)
    run = EvalRun(
        round_no=round_no,
        label_version=label_version or classifier.LABEL_VERSION,
        ruleset_version="rules_v1",
        prompt_version=classifier.PROMPT_VERSION,
        as_of=date.today(),
        started_at=datetime.now(),
        meta={"n": len(pairs)},
    )
    session.add(run)
    session.flush()
    for m in METRICS:
        session.add(EvalResult(run_id=run.id, metric=m, value=metrics[m], meta={}))
    session.commit()
    return {"run_id": run.id, "round_no": round_no, "n": len(pairs), **metrics}


def run_learning_curve(
    session: Session,
    *,
    rounds: int = 6,
    corrections_per_round: int = 15,
    set_id: int | None = None,
) -> list[dict[str, Any]]:
    """6 轮闭环：每轮先纠错（写理由库）→ 重跑打标（吃记忆）→ 在 golden set 上算 4 指标。"""
    if set_id is None:
        sid = build_golden_set(session, force=True)["set_id"]
    else:
        sid = set_id
    session.execute(delete(EvalResult))
    session.execute(delete(EvalRun))
    session.commit()
    results: list[dict[str, Any]] = []
    for r in range(1, rounds + 1):
        n_corr = learning.apply_corrections(session, round_no=r, limit=corrections_per_round)
        classifier.classify_all(session, use_llm=False)
        res = evaluate_round(session, round_no=r, set_id=sid)
        res["corrections"] = n_corr
        res["total_corrections"] = learning.correction_count(session)
        results.append(res)
    return results


def get_curves(session: Session) -> dict[str, Any]:
    runs = session.execute(select(EvalRun).order_by(EvalRun.round_no, EvalRun.id)).scalars().all()
    out: list[dict[str, Any]] = []
    for run in runs:
        metrics = {
            row.metric: float(row.value)
            for row in session.execute(select(EvalResult).where(EvalResult.run_id == run.id)).scalars()
        }
        out.append(
            {
                "run_id": run.id,
                "round_no": run.round_no,
                "label_version": run.label_version,
                "prompt_version": run.prompt_version,
                "metrics": metrics,
            }
        )
    return {"rounds": out}
