# -*- coding: utf-8 -*-
"""pytest 公共配置：保证 `app` 包可被导入（与老测试的 sys.path 处理一致）。"""
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
