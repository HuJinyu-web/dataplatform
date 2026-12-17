# -*- coding: utf-8 -*-
"""JSONL 读取与批量写入工具。"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Iterator

from sqlalchemy import insert
from sqlalchemy.orm import Session

CHUNK = 2000


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def parse_date(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def bulk_insert(session: Session, model, rows: list[dict[str, Any]]) -> int:
    total = 0
    for i in range(0, len(rows), CHUNK):
        chunk = rows[i : i + CHUNK]
        session.execute(insert(model), chunk)
        total += len(chunk)
    return total


def read_master_created_dates(source_dir: Path) -> dict[str, date]:
    """实体创建日期（entity_id -> date），用于 learning/lifecycle。"""
    created: dict[str, date] = {}
    for fname in ("campaigns.jsonl", "ad_groups.jsonl", "ads.jsonl", "keywords.jsonl"):
        path = source_dir / fname
        if not path.exists():
            continue
        for row in iter_jsonl(path):
            d = row.get("created_date")
            if d:
                created[row["entity_id"]] = date.fromisoformat(d)
    return created


def read_entity_names(source_dir: Path) -> dict[str, str]:
    names: dict[str, str] = {}
    for fname in ("campaigns.jsonl", "ad_groups.jsonl", "ads.jsonl", "keywords.jsonl"):
        path = source_dir / fname
        if not path.exists():
            continue
        for row in iter_jsonl(path):
            names[row["entity_id"]] = row.get("entity_name", "")
    return names


def source_dir_default() -> Path:
    return Path(__file__).resolve().parents[4] / "mock_data" / "source"
