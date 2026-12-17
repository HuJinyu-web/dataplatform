# -*- coding: utf-8 -*-
"""AI 广告投放助手 · 生成洞察数据（产品分析审核 30 条 + 分析会话 48 条）。

用法（在 backend 目录）：
    uv run python scripts/ads/seed_analysis.py
    uv run python scripts/ads/seed_analysis.py --seed 20261217

依赖已存在的 ads 事实数据（fact_performance_daily / fact_product_daily / operation_case /
snapshot_entity_daily / dim_product / dim_account）—— 先跑 demo_prep.py 或 load_mock + pipeline。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = WORKSPACE_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ads.services.analysis_gen import GEN_SEED, rebuild_analysis_insights  # noqa: E402
from app.models.database import get_session_local  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 ads 分析会话与产品广告分析审核数据")
    parser.add_argument("--seed", type=int, default=GEN_SEED)
    args = parser.parse_args()

    db = get_session_local()()
    try:
        stats = rebuild_analysis_insights(db, seed=args.seed)
    finally:
        db.close()
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
