# -*- coding: utf-8 -*-
"""MockFileConnector：从 mock_data/source 的 JSONL 读取（离线可复现）。"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Iterator

from .base import AdsConnector


class MockFileConnector:
    name = "mock"

    def __init__(self, source_dir: str | Path | None = None):
        if source_dir is None:
            source_dir = Path(__file__).resolve().parents[4] / "mock_data" / "source"
        self.source_dir = Path(source_dir)

    def _iter(self, filename: str) -> Iterator[dict[str, Any]]:
        path = self.source_dir / filename
        if not path.exists():
            return
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    yield json.loads(line)

    def fetch_accounts(self) -> list[dict[str, Any]]:
        return list(self._iter("accounts.jsonl"))

    def fetch_entities(self, customer_id: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for fname in ("campaigns.jsonl", "ad_groups.jsonl", "ads.jsonl", "keywords.jsonl"):
            for row in self._iter(fname):
                if row.get("customer_id") == customer_id:
                    out.append(row)
        return out

    def fetch_entity_states(self, customer_id: str, stat_date: date) -> list[dict[str, Any]]:
        target = stat_date.isoformat()
        return [
            row
            for row in self._iter("entity_state_daily.jsonl")
            if row.get("customer_id") == customer_id and row.get("stat_date") == target
        ]

    def fetch_performance(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        s, e = start.isoformat(), end.isoformat()
        return [
            row
            for row in self._iter("performance_daily.jsonl")
            if row.get("customer_id") == customer_id and s <= row.get("stat_date", "") <= e
        ]

    def fetch_change_events(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        s, e = start.isoformat(), end.isoformat()
        return [
            row
            for row in self._iter("change_events.jsonl")
            if row.get("customer_id") == customer_id and s <= row.get("stat_date", "") <= e
        ]

    def fetch_context_facts(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        s, e = start.isoformat(), end.isoformat()
        return [
            row
            for row in self._iter("context_facts.jsonl")
            if row.get("customer_id") == customer_id and s <= row.get("start_date", "") <= e
        ]
