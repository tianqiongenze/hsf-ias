"""角色解析必须来自单一来源，且顺序无关（docs/03 §5.7 / docs/05 §2.4 / ADR-HSF-035）。

`user_roles` 来自令牌/数据库角色数组，顺序不保证。修复前本服务 `_role_of` 取"列表中第一个已知角色"，
同一主体的数据范围随顺序漂移（["village","admin"] 得本村、["admin","village"] 得全县）。
收敛到 hsf_common.scope 后，本文件钉两件事：解析规则本身对所有排列成立，且本服务不得再自带副本。
"""
import itertools
import os
import pathlib
import sys

sys.path.insert(0, "/srv")  # 容器内 WORKDIR=/srv；本地由 tests/conftest.py 挂路径
# R-07 同源 fail-closed：导入 hsf_common.web 前必须置 env，测试专用值不入生产面
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-prod-proj-8b2d")

import pytest  # noqa: E402

import hsf_common.scope as scope  # noqa: E402
from app import schema  # noqa: E402

ROLE_PRIORITY = scope.ROLE_PRIORITY


def ctx(*roles):
    return {"user_roles": list(roles), "user_id": "u-1"}


def test_service_delegates_to_shared_resolver():
    """本服务的解析函数即共享实现本体，不是同名复制。"""
    assert schema.resolve_role is scope.resolve_role


def test_service_defines_no_local_copy():
    src = pathlib.Path(schema.__file__).read_text(encoding="utf-8")
    assert "def _role_of" not in src, "角色解析算法不得在子图内重写（ADR-HSF-035）"
    assert 'ROLE_PRIORITY =' not in src, "优先级表不得在子图内另立一份（ADR-HSF-035）"


def test_expected_widest_role_per_pair():
    """优先级表本身即"数据范围宽度降序"：admin > town > village > coop > keeper。"""
    assert ROLE_PRIORITY == ("admin", "town", "village", "coop", "keeper")


@pytest.mark.parametrize("roles", [p for n in (2, 3) for p in itertools.permutations(ROLE_PRIORITY, n)])
def test_role_resolution_is_order_independent(roles):
    resolved = {schema.resolve_role(ctx(*perm)) for perm in itertools.permutations(roles)}
    assert len(resolved) == 1, f"同一角色集合解析出多个主角色：{roles} → {resolved}"
    assert resolved.pop() == min(roles, key=ROLE_PRIORITY.index)


@pytest.mark.parametrize("roles", ([], ["readonly"], ["ADMIN"], [None], ["admin", "admin"]))
def test_unknown_or_degenerate_roles(roles):
    got = schema.resolve_role(ctx(*roles))
    if "admin" in roles:
        assert got == "admin"
    else:
        assert got == ""


def test_keeper_alone_is_not_a_land_scope():
    """keeper 解析成功不代表有地块范围：land 侧仍须落到 deny（见 land 矩阵用例）。"""
    assert schema.resolve_role(ctx("keeper")) == "keeper"


def test_missing_or_none_ctx_key():
    assert schema.resolve_role({"user_id": "u-1"}) == ""
    assert schema.resolve_role({"user_roles": None, "user_id": "u-1"}) == ""


class _Info:
    """strawberry.Info 替身：resolver 只读 `.context`。"""

    def __init__(self, c):
        self.context = c


# ── 分页边界（docs/05 §2.2 / ADR-HSF-036：上下界都钳，负值不得进 SQL）──────────
@pytest.mark.parametrize("page,size,expected", [
    (1, 20, (1, 20)),
    (0, 20, (1, 20)),
    (1, 0, (1, 1)),
    (1, -5, (1, 1)),
    (2, 5000, (2, 100)),
])
def test_paging_bounds_clamped(monkeypatch, page, size, expected):
    seen = {}

    def _list(p, sz, state=None, build_year=None, prefix=None):
        seen.update(page=p, size=sz)
        return 0, []

    monkeypatch.setattr(schema.repo, "list_projects", _list)
    out = schema.Query.farm_projects(None, _Info(ctx("admin")), None, None, page, size)
    assert (out.page, out.size) == expected
    assert (seen["page"], seen["size"]) == expected, "钳制必须发生在进 SQL 之前"
