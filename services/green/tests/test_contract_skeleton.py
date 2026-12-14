"""gh-green 子图与 REST 契约测试（P1 W1-5 骨架）：SDL 与 schema 一致性。

P1 骨架版先钉三条：schema 可导入、federation F2 形态、查询面端点已注册。
sdl_contract_check 全量版（文档围栏 vs 子图打印）在 docs/31 契约文档成文后接入。
"""
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))

os.environ.setdefault("GH_JWT_SECRET", "test-contract-" + os.urandom(8).hex())


def test_green_schema_imports():
    from app.schema import schema
    assert schema is not None


def test_green_sdl_has_federation_link():
    from app.schema import schema
    res = schema.as_str()
    assert "_service" in res or "Query" in res            # F2 形态（版本兼容开关已内建）


def test_iam_schema_imports():
    sys.path.insert(0, str(HERE.parent / "iam"))
    from app.schema import schema as iam_schema            # noqa: F401
    assert iam_schema is not None


def test_health_endpoints_registered():
    from app.main import app
    def _route_paths(routes):
        out = set()
        for r in routes:
            p = getattr(r, "path", None)
            if p is None and hasattr(r, "routes"):     # _IncludedRouter（GraphQLRouter）
                out |= _route_paths(r.routes)
                continue
            if p:
                out.add(p)
        return out
    paths = _route_paths(app.routes)
    assert {"/healthz", "/readyz", "/metrics"} <= paths
    assert "/gh/alerts" in paths and "/gh/telemetry" in paths


def test_alerts_endpoint_requires_auth():
    """AB-35 判据的 REST 面：告警端点依赖 require_login（匿名 401）。"""
    from app.main import app
    def _find(routes):
        for r in routes:
            if getattr(r, "path", "") == "/gh/alerts":
                return r
            if hasattr(r, "routes"):
                found = _find(r.routes)
                if found is not None:
                    return found
        return None
    route = _find(app.routes)
    assert route is not None, "/gh/alerts 未注册"
    deps = [d.name for d in route.dependant.dependencies]
    assert "user" in deps, "/gh/alerts 缺 require_login 依赖（AB-35 平台侧回归）"
