# -*- coding: utf-8 -*-
"""生命周期判定 + Mock 商品日销（SKU 级）。"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Iterable

from app.ads.domain import config as domain_config


def _stages() -> dict:
    return domain_config.lifecycle().get("stages", {})


def lifecycle_stage(entity_or_launch: dict | date, day: date) -> str:
    """按 lifecycle.yml：天数优先的简化判定（模拟投手与 pipeline 共用）。

    launch: 未满 30 天；decline: 到达 decline_day；growth: <90 天；mature: 其余。
    """
    stages = _stages()
    if isinstance(entity_or_launch, dict):
        launch = entity_or_launch["created_date"]
        decline_day = (entity_or_launch.get("meta") or {}).get("decline_day")
    else:
        launch = entity_or_launch
        decline_day = None
    days = (day - launch).days
    if days < stages.get("launch", {}).get("max_days", 30):
        return "launch"
    if decline_day is not None and day >= decline_day:
        return "decline"
    if days < stages.get("growth", {}).get("max_days", 90):
        return "growth"
    return "mature"


def product_daily_rows(
    products: list[dict[str, Any]], start: date, days: int, seed: int
) -> Iterable[dict[str, Any]]:
    rng = random.Random(seed + 17)
    for p in products:
        for d in range(days):
            day = start + timedelta(days=d)
            if day < p["launch_date"]:
                continue
            age = (day - p["launch_date"]).days
            if age < 30:
                factor = 0.30 + 0.70 * (age / 30.0)
            elif age < 90:
                factor = 1.0 + 0.50 * ((age - 30) / 30.0 if age < 60 else 1.0)
            else:
                factor = 1.50
            decline_offset = p.get("decline_offset")
            if decline_offset is not None and age >= decline_offset:
                factor *= max(0.20, 1.0 - 0.02 * (age - decline_offset))
            orders = max(0, int(round(p["base_orders"] * factor * rng.uniform(0.75, 1.25))))
            units = orders
            revenue = round(units * p["price"], 2)
            yield {"stat_date": day.isoformat(), "sku": p["sku"], "orders": orders, "units": units, "revenue": revenue}
