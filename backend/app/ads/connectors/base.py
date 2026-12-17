# -*- coding: utf-8 -*-
"""外部数据源 Connector 协议。真实接入（Google Ads API）与离线 mock 都实现同一套方法。"""
from __future__ import annotations

from datetime import date
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class AdsConnector(Protocol):
    name: str

    def fetch_accounts(self) -> list[dict[str, Any]]:
        """账户列表：customer_id / name / currency_code / timezone。"""
        ...

    def fetch_entities(self, customer_id: str) -> list[dict[str, Any]]:
        """实体主数据：campaign / ad_group / ad / keyword。"""
        ...

    def fetch_entity_states(self, customer_id: str, stat_date: date) -> list[dict[str, Any]]:
        """某日全量实体状态快照（用于 snapshot diff 识别操作）。"""
        ...

    def fetch_performance(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        """实体-日绩效指标。"""
        ...

    def fetch_change_events(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        """变更事件（change_event / change_status 资源）。"""
        ...

    def fetch_context_facts(self, customer_id: str, start: date, end: date) -> list[dict[str, Any]]:
        """外部上下文（大促/断货/竞品等）。"""
        ...


def get_connector(name: str = "mock", **kwargs: Any) -> AdsConnector:
    if name == "mock":
        from .mock_file import MockFileConnector

        return MockFileConnector(**kwargs)
    if name == "google":
        from .google_ads import GoogleAdsConnector

        return GoogleAdsConnector(**kwargs)
    raise ValueError(f"unknown connector: {name}")
