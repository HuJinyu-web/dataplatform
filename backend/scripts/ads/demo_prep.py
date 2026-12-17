#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P8 一键准备演示数据（在 backend 目录执行）:

    uv run python scripts/ads/demo_prep.py

步骤: [seed mock source] → load_mock → run_pipeline(all) → 打印摘要
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = BACKEND_DIR / "scripts" / "ads"
SOURCE_DIR = BACKEND_DIR.parent / "mock_data" / "source"


def run(name: str, cmd: list[str]) -> None:
    print(f"\n=== [{name}] {' '.join(cmd)}")
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=str(BACKEND_DIR))
    if proc.returncode != 0:
        raise SystemExit(f"[{name}] failed with exit code {proc.returncode}")
    print(f"=== [{name}] done in {time.time() - t0:.1f}s")


def main() -> None:
    parser = argparse.ArgumentParser(description="演示数据一键准备")
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--force-seed", action="store_true", help="即使已有 mock 数据也重新生成")
    args = parser.parse_args()

    py = sys.executable
    need_seed = args.force_seed or not (SOURCE_DIR / "entity_state_daily.jsonl").exists()
    if need_seed:
        run("seed", [py, str(SCRIPTS_DIR / "seed_mock_source.py"), "--seed", str(args.seed), "--days", str(args.days), "--out", str(SOURCE_DIR)])
    else:
        print(f"[skip] seed (already exists: {SOURCE_DIR})")

    run("load_mock", [py, str(SCRIPTS_DIR / "load_mock.py"), "--source", str(SOURCE_DIR), "--reset"])
    run("pipeline", [py, str(SCRIPTS_DIR / "run_pipeline.py"), "--stage", "all", "--source", str(SOURCE_DIR), "--rounds", str(args.rounds)])
    run("analysis", [py, str(SCRIPTS_DIR / "seed_analysis.py"), "--seed", str(args.seed)])

    summary = SOURCE_DIR / "_stats.json"
    if summary.exists():
        print("\n=== source stats ===")
        print(summary.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
