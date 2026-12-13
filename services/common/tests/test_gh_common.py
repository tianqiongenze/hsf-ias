# gh_common 单元测试（P1 首周 W1-2；矩阵测试形态对齐 HSF test_scope/test_paging/test_cache）
import importlib
import json
import os
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))                      # services/common

os.environ.setdefault("GH_JWT_SECRET", "test-only-random-" + os.urandom(8).hex())
os.environ.setdefault("GH_FIELD_KEY", os.urandom(32).hex())
os.environ.setdefault("GH_REDIS_URL", "")          # 缓存测试走旁路

from gh_common import scope, paging, cache, crypto  # noqa: E402
from gh_common import alert_scope, db as gh_db  # noqa: E402

ALL_ROLES = ("park_admin", "zone_lead", "device_admin", "safety_inspector", "operator")
PARK = "P530600101"
ZONE = "Z53060010101"


# ── scope：解析算法与优先级（矩阵全排列，顺序无关）────────────────────────────────
def test_widest_park_admin_wins():
    assert scope.widest_of(ALL_ROLES) == "park_admin"


def test_widest_order_independent_pairs():
    for n in (2, 3):
        import itertools
        for roles in itertools.combinations(ALL_ROLES, n):
            got = {scope.widest_of(list(p)) for p in itertools.permutations(roles)}
            assert len(got) == 1, f"顺序依赖缺陷：{roles} → {got}"


def test_unknown_role_is_empty():
    assert scope.widest_of(["readonly"]) == ""
    assert scope.widest_of([]) == ""
    assert scope.widest_of(None) == ""


def test_resolve_role_uses_user_roles_key():
    assert scope.resolve_role({"user_roles": ["zone_lead", "operator"]}) == "zone_lead"
    assert scope.resolve_role({}) == ""


def test_jwt_role_rest_channel():
    assert scope.jwt_role({"roles": ["operator", "park_admin"]}) == "park_admin"
    assert scope.jwt_role({"roles": []}) is None


def test_no_priority_table_duplication_in_services():
    """ADR-035 形态：services/*/app 下禁止再定义优先级表/解析函数（static_gate 同款断言）。"""
    import re
    dup = re.compile(r"^\s*def (?:scope_where|_role_of)\b|^\s*(ROLE|GH_ROLE)_PRIORITY\s*=", re.M)
    for p in (HERE.parent / "iam" / "app").glob("*.py"):
        src = p.read_text(encoding="utf-8")
        assert not dup.search(src), f"{p.name} 自带角色解析"


# ── alert_scope：谓词形状（打桩 db，不碰真库）────────────────────────────────────
@pytest.fixture
def fake_db(monkeypatch):
    """打桩 gh_common.db 模块属性（alert_scope 延迟 `from . import db` 的解析目标）+ 清缓存。"""
    calls = []

    class _DB:
        @staticmethod
        def query(sql, args=(), one=False):
            calls.append((sql, args))
            if "party" in sql:
                return {"org_code": PARK, "role": ""}
            return []

    monkeypatch.setattr(gh_db, "query", _DB.query, raising=False)
    monkeypatch.setattr(alert_scope, "_org_cache", {})
    monkeypatch.setattr(alert_scope, "_zones_cache", {})
    return calls


def test_park_admin_unfiltered(fake_db):
    assert alert_scope.scope_where("park_admin", 1) == ("", [])


def test_zone_lead_without_zones_is_deny(fake_db):
    assert alert_scope.scope_where("zone_lead", 2) == ("1=0", [])


def test_unknown_role_is_deny(fake_db):
    assert alert_scope.scope_where("hacker", 3) == ("1=0", [])


def test_missing_org_is_deny(monkeypatch):
    """查不到组织（db 打桩返回空行）→ 谓词 `1=0`；db 本身 fail-closed 缺 env 抛错属 db 层行为，
    由 test_db_fail_closed_without_env 单测覆盖。"""
    monkeypatch.setattr(alert_scope, "_org_cache", {})
    monkeypatch.setattr(alert_scope, "_zones_cache", {})
    monkeypatch.setattr(gh_db, "query", staticmethod(lambda *a, **k: {}), raising=False)
    assert alert_scope.scope_where("operator", 9) == ("1=0", [])


def test_db_fail_closed_without_env(monkeypatch):
    """AB-42 口径：db 无缺省 DSN——env 缺失时连接即抛 RuntimeError，不得静默回退。"""
    from gh_common import db
    monkeypatch.setattr(db, "DSN_HOST", "")
    monkeypatch.setattr(db, "DSN_USER", "")
    monkeypatch.setattr(db, "DSN_PASS", "")
    with pytest.raises(RuntimeError, match="fail-closed"):
        db._connect()


def test_in_placeholder_count_matches_args(fake_db, monkeypatch):
    """zone_lead 有两个园区 → IN(%s,%s) 占位符数 == 参数数；party 查询走 fake_db，villages 查询走本桩。"""
    monkeypatch.setattr(alert_scope, "_zones_cache", {})

    def _query(sql, args=(), one=False):
        if "party" in sql:
            return {"org_code": PARK, "role": ""}
        return [{"park_code": PARK}, {"park_code": ZONE}]

    monkeypatch.setattr(gh_db, "query", staticmethod(_query), raising=False)
    frag, args = alert_scope.scope_where("zone_lead", 4)
    assert frag.count("%s") == len(args) == 2


# ── paging：钳制边界 ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("page,size,want", [
    (0, 20, (1, 20)), (-3, 20, (1, 20)), (5, 0, (5, 1)), (5, -2, (5, 1)),
    (1, 500, (1, 100)), (999999, 100, (100, 100)),
])
def test_clamp_page(page, size, want):
    assert paging.clamp_page(page, size) == want


def test_clamp_offset_caps_deep_pages():
    # MAX_OFFSET=10000：page 上限按 s=100 折算为 100 页 → offset 最大 99*100=9900（页 100 = 第 100 页）
    assert paging.clamp_offset(999999, 100) == 99 * 100
    assert paging.clamp_offset(3, 20) == 40


# ── cache：L1 旁路与失效 ────────────────────────────────────────────────────────
def test_cached_without_redis_runs_loader(monkeypatch):
    monkeypatch.setattr(cache, "_redis", lambda: None)
    calls = []
    v1 = cache.cached("k1", 60, lambda: (calls.append(1), "v")[1])
    v2 = cache.cached("k1", 60, lambda: (calls.append(2), "v")[1])
    assert v1 == v2 == "v" and len(calls) >= 1      # 无 Redis：至少 loader 一次，L1 兜底


def test_invalidate_prefix_clears_l1(monkeypatch):
    monkeypatch.setattr(cache, "_redis", lambda: None)
    cache._L1.clear()
    cache.cached("gh:stat:x", 60, lambda: 7)
    cache.invalidate_prefix("gh:stat:")
    assert "gh:stat:x" not in cache._L1


# ── crypto：往返与 fail-closed ──────────────────────────────────────────────────
def test_field_encrypt_roundtrip():
    token = crypto.field_encrypt("13800000601")
    assert crypto.field_decrypt(token) == "13800000601"


def test_field_encrypt_output_is_b64_with_nonce():
    import base64
    token = crypto.field_encrypt("x")
    blob = base64.b64decode(token)
    assert len(blob) > 12                              # nonce(12) + ct


def test_sm3_digest_known_shape():
    d = crypto.sm3(b"abc")
    assert len(d) == 64 and all(c in "0123456789abcdef" for c in d)
