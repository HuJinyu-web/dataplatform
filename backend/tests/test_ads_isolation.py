# -*- coding: utf-8 -*-
"""隔离守卫：ads 域只能依赖少量通用设施，防止同仓双域退化成耦合。"""
import ast
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
ADS_DIR = BACKEND_DIR / "app" / "ads"

ALLOWED_APP_PREFIXES = (
    "app.ads",
    "app.core",
    "app.config",
    "app.models.database",
    "app.models.user",
    "app.deps",
    "app.services.auth",
)


def _iter_imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue  # 包内相对导入
            if node.module:
                yield node.module


def _is_allowed(module: str) -> bool:
    if not module.startswith("app."):
        return True
    return any(module == p or module.startswith(p + ".") for p in ALLOWED_APP_PREFIXES)


def test_ads_does_not_import_legacy_domain():
    files = sorted(ADS_DIR.rglob("*.py"))
    assert files, "ads 包为空？"
    illegal = []
    for f in files:
        for module in _iter_imports(f):
            if not _is_allowed(module):
                illegal.append(f"{f.relative_to(BACKEND_DIR)} -> {module}")
    assert not illegal, "ads 包不允许依赖老领域模块:\n" + "\n".join(illegal)
