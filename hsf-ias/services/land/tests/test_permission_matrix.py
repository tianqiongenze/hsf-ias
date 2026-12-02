"""权限矩阵一致性回归（docs/03 §5.7 / docs/05 §2.4，FR-702；docs/28 G-10 的 land 域切片）。

把"五角色 × 数据范围"的矩阵口径从散文变成可执行断言：读路径越权必须是**空集**（filters=None），
写/点查越权必须被拒（_out_of_scope=True），且缺 org 时一律 deny（防 LIKE '%%' 全县泄漏）。
"""
import os
import sys

sys.path.insert(0, "/srv")  # 容器内 WORKDIR=/srv；本地由 tests/conftest.py 挂路径
# R-07 同源 fail-closed：导入 hsf_common.web 前必须置 env，测试专用值不入生产面
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-not-for-prod-land-4a7c")

import pytest  # noqa: E402

from app import schema as s  # noqa: E402

COUNTY = "350121"
TOWN = "350121101"
VILLAGE = "350121101201"
OTHER_TOWN = "350121902"


@pytest.fixture
def orgs(monkeypatch):
    """org 主数据替身：只决定"某人属于哪个村/乡镇"，不参与范围判定逻辑。"""
    table = {VILLAGE: VILLAGE, TOWN: TOWN, "u-coop": "", "u-nobody": ""}

    def party_org(user_id):
        return table.get(user_id, VILLAGE if user_id.startswith("u-") else None)

    monkeypatch.setattr(s.repo, "party_org", party_org)
    return table


def ctx(role, uid="u-1", extra=()):
    return {"user_roles": [role, *extra], "user_id": uid}


# ── 矩阵行：一张图/地块查询（landParcels/landGeojson/landStats） ──────────────
def test_admin_scope_is_county_wide(orgs):
    assert s._scope(ctx("admin")) == {"kind": "all"}
    assert s._filters({"kind": "all"}, None) == {"village_like": None, "village_eq": None,
                                                "holder_id": None}


def test_town_scope_is_village_set_of_town(orgs):
    scope = s._scope(ctx("town", uid=TOWN))
    assert scope["kind"] == "prefix" and scope["org"] == TOWN
    # 本乡镇村内可查；跨乡镇点查越权
    assert s._filters(scope, TOWN) == {"village_like": TOWN, "village_eq": None, "holder_id": None}
    assert s._out_of_scope(scope, OTHER_TOWN) is True
    assert s._filters(scope, OTHER_TOWN) is None


def test_village_scope_is_exact_own_village(orgs):
    scope = s._scope(ctx("village", uid=VILLAGE))
    assert scope == {"kind": "exact", "org": VILLAGE}
    assert s._filters(scope, VILLAGE) == {"village_like": None, "village_eq": VILLAGE,
                                          "holder_id": None}
    assert s._out_of_scope(scope, OTHER_TOWN) is True
    assert s._filters(scope, OTHER_TOWN) is None


def test_keeper_has_no_land_scope(orgs):
    """矩阵要求 keeper 地块范围为空集（不是"不过滤"）。"""
    scope = s._scope(ctx("keeper"))
    assert scope == {"kind": "deny"}
    assert s._filters(scope, None) is None
    assert s._filters(scope, VILLAGE) is None


def test_coop_scope_is_holder_bound(orgs):
    scope = s._scope(ctx("coop", uid="u-coop"))
    assert scope == {"kind": "holder", "holder": "u-coop"}
    filters = s._filters(scope, None)
    assert filters["holder_id"] == "u-coop"
    # holder 范围与任意 village_code 组合仍必须带 holder_id（不得退化成全表）
    assert s._filters(scope, VILLAGE)["holder_id"] == "u-coop"


@pytest.mark.parametrize("roles", ([], ["unknown"], ["readonly"], [""]))
def test_unmapped_roles_denied(orgs, roles):
    scope = s._scope({"user_roles": roles, "user_id": "u-1"})
    assert scope == {"kind": "deny"}
    assert s._filters(scope, VILLAGE) is None


# ── 越权泄漏防护（缺 org / 角色拼接 / user_roles 缺失） ─────────────────────
def test_missing_org_denies_instead_of_prefix_leak(monkeypatch):
    """town/village 无 org 主数据时必须 deny：否则 LIKE '%%' 等于放开全县。"""
    monkeypatch.setattr(s.repo, "party_org", lambda uid: "")
    assert s._scope(ctx("town")) == {"kind": "deny"}
    assert s._scope(ctx("village")) == {"kind": "deny"}
    assert s._filters(s._scope(ctx("village")), VILLAGE) is None


def test_absent_user_roles_denied(orgs):
    assert s._scope({"user_id": "u-1"}) == {"kind": "deny"}
    assert s._scope({"user_roles": None, "user_id": "u-1"}) == {"kind": "deny"}


def test_highest_role_wins_regardless_of_order(orgs):
    """多角色主体的范围取最宽者，且与 user_roles 顺序无关（防"顺序即权限"隐式提权）。"""
    a = s._scope(ctx("village", uid=VILLAGE, extra=["admin"]))
    b = s._scope({"user_roles": ["admin", "village"], "user_id": VILLAGE})
    assert a == b == {"kind": "all"}


def test_coop_cannot_escape_by_claiming_keeper_or_empty_roles(orgs):
    """coop 降为未知角色只会更窄（deny），不会因角色列表为空而放开范围。"""
    assert s._filters(s._scope(ctx("coop", uid="u-coop")), None)["holder_id"] == "u-coop"
    assert s._filters(s._scope({"user_roles": [], "user_id": "u-coop"}), None) is None


# ── 点查越权语义（矩阵尾注：越权读→空集或 403） ────────────────────────────
@pytest.mark.parametrize("role,uid,probe,expected", (
    ("village", VILLAGE, VILLAGE, False),
    ("village", VILLAGE, OTHER_TOWN, True),
    ("town", TOWN, VILLAGE, False),
    ("town", TOWN, OTHER_TOWN, True),
))
def test_point_read_out_of_scope(orgs, role, uid, probe, expected):
    assert s._out_of_scope(s._scope(ctx(role, uid=uid)), probe) is expected


def test_out_of_scope_never_widens_when_probe_missing(orgs):
    """未提供 village_code 的点查不能因缺少探针而放开范围（交仓储按 scope 过滤）。"""
    assert s._out_of_scope(s._scope(ctx("village", uid=VILLAGE)), None) is False
    assert s._filters(s._scope(ctx("keeper")), None) is None

def test_land_reads_the_shared_resolver():
    """land 不再自带解析算法：单一定义点 + 直接复用（ADR-HSF-035）。"""
    import pathlib

    import hsf_common.scope as shared
    assert s.resolve_role is shared.resolve_role
    src = pathlib.Path(s.__file__).read_text(encoding="utf-8")
    assert "def _role_of" not in src
    assert "ROLE_PRIORITY =" not in src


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
def test_paging_bounds_clamped(orgs, monkeypatch, page, size, expected):
    seen = {}

    def _list(p, sz, **kw):
        seen.update(page=p, size=sz)
        return 0, []

    monkeypatch.setattr(s.repo, "list_parcels", _list)
    out = s.Query.land_parcels(None, _Info(ctx("admin")), None, page, size)
    assert (out.page, out.size) == expected
    assert (seen["page"], seen["size"]) == expected, "钳制必须发生在进 SQL 之前"
