#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 mock_data/source 里的维度表与商品日销、上下文事实载入 `ads` schema。

用法（在 backend 目录）:
    uv run python scripts/ads/load_mock.py --source ../mock_data/source --reset
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import create_engine, delete, insert, text
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ads.domain import config as domain_config  # noqa: E402
from app.ads.models import (  # noqa: E402
    ContextFact,
    DimAccount,
    DimOperationType,
    DimProduct,
    DimTargetSetting,
    FactProductDaily,
)
from app.config import get_settings  # noqa: E402


def _iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def _parse_date(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def load(source: Path, reset: bool) -> dict[str, int]:
    engine = create_engine(get_settings().database_url, pool_pre_ping=True)
    counts: dict[str, int] = {}
    with Session(engine) as session:
        if reset:
            for model in (ContextFact, FactProductDaily, DimTargetSetting, DimProduct, DimAccount, DimOperationType):
                session.execute(delete(model))
            session.commit()

        # dim_account
        n = 0
        for row in _iter_jsonl(source / "accounts.jsonl"):
            session.merge(DimAccount(customer_id=row["customer_id"], name=row["name"], currency_code=row.get("currency_code", "USD"), timezone=row.get("timezone", "UTC")))
            n += 1
        counts["dim_account"] = n

        # dim_product
        n = 0
        for row in _iter_jsonl(source / "products.jsonl"):
            session.merge(DimProduct(
                sku=row["sku"], title=row["title"], category=row.get("category", ""),
                launch_date=_parse_date(row["launch_date"]), price=row["price"], cost=row["cost"],
                gross_margin=row["gross_margin"], breakeven_roas=row["breakeven_roas"],
            ))
            n += 1
        counts["dim_product"] = n

        # dim_target_setting（简单重置式加载）
        session.execute(delete(DimTargetSetting))
        n = 0
        for row in _iter_jsonl(source / "target_settings.jsonl"):
            session.add(DimTargetSetting(
                customer_id=row["customer_id"], scope_level=row["scope_level"], scope_id=row["scope_id"],
                effective_from=_parse_date(row["effective_from"]), effective_to=_parse_date(row.get("effective_to")),
                target_roas=row.get("target_roas"), target_cpa=row.get("target_cpa"), target_tacos=row.get("target_tacos"),
                max_budget_micros=row.get("max_budget_micros"), source=row.get("source", "manual"),
                formula_code=row.get("formula_code"), set_by=row.get("set_by"), note=row.get("note"),
            ))
            n += 1
        counts["dim_target_setting"] = n

        # dim_operation_type
        n = 0
        for code, op in domain_config.operation_index().items():
            session.merge(DimOperationType(
                code=code, family=op["family"], direction=op["direction"], level=op["level"],
                label=op["label"], description=op.get("description"),
            ))
            n += 1
        counts["dim_operation_type"] = n

        # fact_product_daily
        session.execute(delete(FactProductDaily))
        rows = [
            {
                "stat_date": _parse_date(r["stat_date"]), "sku": r["sku"], "orders": r["orders"],
                "units": r["units"], "revenue": r["revenue"],
            }
            for r in _iter_jsonl(source / "product_daily.jsonl")
        ]
        if rows:
            session.execute(insert(FactProductDaily), rows)
        counts["fact_product_daily"] = len(rows)

        # context_fact
        session.execute(delete(ContextFact))
        rows = [
            {
                "customer_id": r["customer_id"], "fact_type": r["fact_type"], "entity_level": r.get("entity_level", "account"),
                "entity_id": r.get("entity_id", ""), "start_date": _parse_date(r["start_date"]),
                "end_date": _parse_date(r.get("end_date")), "value_num": r.get("value_num"),
                "description": r.get("description", ""), "source": r.get("source", "mock"),
            }
            for r in _iter_jsonl(source / "context_facts.jsonl")
        ]
        if rows:
            session.execute(insert(ContextFact), rows)
        counts["context_fact"] = len(rows)

        session.commit()

    with engine.connect() as conn:
        conn.execute(text("ANALYZE"))
        conn.commit()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="加载 mock 维度表到 ads schema")
    parser.add_argument("--source", type=str, default=str(BACKEND_DIR.parent / "mock_data" / "source"))
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    counts = load(Path(args.source), args.reset)
    print(json.dumps(counts, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
