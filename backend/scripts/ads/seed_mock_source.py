#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成 mock 数据源（JSONL）：3 账户 / 180 天 / ~1500 操作 / 带 ground truth。

用法（在 backend 目录）:
    uv run python scripts/ads/seed_mock_source.py --seed 20261217 --days 180
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ads.services.mock.master import build_master  # noqa: E402
from app.ads.services.mock.operator import simulate_to_files  # noqa: E402

DEFAULT_START = date(2026, 7, 1)


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 Google Ads mock 数据源")
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--start", type=str, default=DEFAULT_START.isoformat())
    parser.add_argument("--out", type=str, default=str(BACKEND_DIR.parent / "mock_data" / "source"))
    args = parser.parse_args()

    start = date.fromisoformat(args.start)
    out_dir = Path(args.out)
    master = build_master(args.seed, start, args.days)
    stats = simulate_to_files(master, args.seed, start, args.days, out_dir)
    stats.update(seed=args.seed, start=args.start, days=args.days, output=str(out_dir))
    (out_dir / "_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
