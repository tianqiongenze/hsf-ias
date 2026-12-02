"""facility 数据范围矩阵（docs/03 §5.7 / docs/05 §2.4；G-10 的设施与工单域）。

_scope 返回的是 SQL 谓词元组，可直接比对——无需活库。钉三件既有语义：
① 未登录/未知角色/组织缺失一律 1=0（空集，查询越权不报错也不泄漏）；
② 多角色主体解析与 user_roles 顺序无关（经 hsf_common.scope，ADR-HSF-035）；
③ keeper 与 coop 的谓词各按自己的维度收窄，不互相放宽。
"""
import itertools
import types
import os
import sys

sys.path.insert(0, "/srv")  # 容器内 WORKDIR=/srv；本地由 tests/conftest.py 挂路径
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-prod-fac-2f9a")

import pytest  # noqa: E402

from app import schema  # noqa: E402

DENY = ("1=0", ())
TOWN_ORG = "350121101"
VILLAGE_ORG = "350121101201"


@pytest.fixture
def orgs(monkeypatch):
    table = {1: TOWN_ORG, 2: VILLAGE_ORG, 3: "", 4: None}
    monkeypatch.setattr(schema.repo, "party_org",
                        lambda uid: {"org_code": table[uid]} if table.get(uid) else None)
    return table


def ctx(uid, *roles):
    return {"user_id": uid, "user_roles": list(roles)}


def scope_of(uid, kind, *roles):
    return schema._scope(ctx(uid, *roles), kind)


# ── 单角色基线 ────────────────────────────────────────────────────────────
def test_admin_sees_everything(orgs):
    for kind in ("facility", "workorder"):
        assert scope_of(2, kind, "admin") == ("1=1", ())


def test_town_is_prefix_within_own_town(orgs):
    assert scope_of(1, "facility", "town") == ("village_code LIKE %s", (TOWN_ORG + "%",))
    assert scope_of(1, "workorder", "town") == ("village_code LIKE %s", (TOWN_ORG + "%",))


def test_village_is_exact_match(orgs):
    assert scope_of(2, "facility", "village") == ("village_code = %s", (VILLAGE_ORG,))


@pytest.mark.parametrize("kind,expected", [
    ("workorder", ("assignee_id = %s", (2,))),
    ("facility", ("code IN (SELECT facility_code FROM hsf_biz.facility_workorder "
                  "WHERE assignee_id=%s)", (2,)))])
def test_keeper_narrows_by_assignment(orgs, kind, expected):
    assert scope_of(2, kind, "keeper") == expected


@pytest.mark.parametrize("kind,expected", [
    ("workorder", ("reporter_id = %s", (2,))),
    ("facility", ("parcel_code IN (SELECT code FROM hsf_md.land_parcel WHERE holder_id=%s)",
                  (2,)))])
def test_coop_narrows_by_own_reports(orgs, kind, expected):
    assert scope_of(2, kind, "coop") == expected


# ── 失败关闭 ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("roles", ([], ["readonly"], ["ADMIN"], ["auditor"], [None]))
def test_unknown_roles_denied(orgs, roles):
    for kind in ("facility", "workorder"):
        assert schema._scope({"user_id": 2, "user_roles": roles}, kind) == DENY


def test_missing_org_denies_town_and_village(orgs):
    """组织缺失不得退回全县：town/village 无 org_code 即空集。"""
    for uid in (3, 4):
        for role in ("town", "village"):
            assert scope_of(uid, "facility", role) == DENY
            assert scope_of(uid, "workorder", role) == DENY


def test_village_without_org_does_not_fall_through_to_keeper(orgs):
    """双持 village+keeper 且组织缺失：沿用重构前口径——不降级到 keeper 谓词，直接空集。"""
    assert scope_of(3, "facility", "village", "keeper") == DENY


def test_anonymous_uid_zero_denied(orgs):
    assert schema._scope({"user_id": 0, "user_roles": []}, "workorder") == DENY


# ── 多角色顺序无关（ADR-HSF-035 在本域的落地）───────────────────────────────
@pytest.mark.parametrize("kind", ("facility", "workorder"))
@pytest.mark.parametrize("roles", [c for n in (2, 3) for c in itertools.combinations(
    ("admin", "town", "village", "keeper", "coop"), n)])
def test_predicate_is_independent_of_token_role_order(orgs, kind, roles):
    results = {scope_of(2, kind, *perm) for perm in itertools.permutations(roles)}
    assert len(results) == 1, f"角色集合 {roles} 在不同令牌顺序下给出不同范围：{results}"


@pytest.mark.parametrize("kind", ("facility", "workorder"))
def test_widest_held_role_wins(orgs, kind):
    assert scope_of(2, kind, "keeper", "admin") == ("1=1", ())
    assert scope_of(2, kind, "village", "town") == ("village_code LIKE %s", (TOWN_ORG + "%",))
    assert scope_of(1, kind, "coop", "town") == ("village_code LIKE %s", (TOWN_ORG + "%",))


def test_coop_plus_keeper_keeps_keeper_dimension(orgs):
    """两套口径不可比较，顺序表决定走 keeper：断言固定，防止无意翻转成 coop 而放宽工单可见集。"""
    assert scope_of(2, "workorder", "coop", "keeper") == ("assignee_id = %s", (2,))
    assert scope_of(2, "workorder", "keeper", "coop") == ("assignee_id = %s", (2,))


def test_facility_reads_the_shared_resolver():
    """解析算法与优先级表都只允许定义在 hsf_common.scope（ADR-HSF-035）；本域只留谓词映射。"""
    import pathlib

    import hsf_common.scope as shared
    assert schema.resolve_role is shared.resolve_role
    src = pathlib.Path(schema.__file__).read_text(encoding="utf-8")
    assert "def _role_of" not in src
    assert "\nROLE_PRIORITY =" not in src
    assert "\nFACILITY_PRIORITY =" not in src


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
def _fac(page, size, monkeypatch):
    seen = {}

    def _list(*a, **kw):
        seen.update(page=a[-2], size=a[-1])
        return {"total": 0, "rows": []}

    monkeypatch.setattr(schema.repo, "facilities", _list)
    out = schema.Query.facilities(None, _Info(ctx(2, "admin")), None, None, None, page, size)
    return out, seen


@pytest.mark.parametrize("page,size,expected", [
    (1, 20, (1, 20)),
    (0, 20, (1, 20)),
    (1, -5, (1, 1)),
    (2, 5000, (2, 100)),
])
def test_top_level_paging_bounds_clamped(orgs, monkeypatch, page, size, expected):
    """顶层设施列表：上下界都钳，且钳制值必须传到 repo（否则负 LIMIT 进 SQL）。"""
    out, seen = _fac(page, size, monkeypatch)
    assert (out.page, out.size) == expected
    assert (seen["page"], seen["size"]) == expected


def test_nested_workorder_cap_is_fifty(monkeypatch):
    """嵌套工单列表口径上限 50（05 号 §2.2），与顶层 100 是两种契约，不合并成一个常量。"""
    seen = {}

    def _wo(code, p_, sz):
        seen.update(code=code, page=p_, size=sz)
        return {"total": 0, "rows": []}

    monkeypatch.setattr(schema.repo, "workorders_of_facility", _wo)
    wo = schema.Facility.workorders  # 类属性即被包装的原函数，绕开 strawberry 描述符
    out = wo(types.SimpleNamespace(code="F1"), 0, 999)
    assert (out.page, out.size) == (1, 50)
    assert seen == {"code": "F1", "page": 1, "size": 50}, "钳制必须发生在进 SQL 之前"
