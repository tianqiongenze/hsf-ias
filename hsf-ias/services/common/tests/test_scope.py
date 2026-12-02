"""hsf_common.scope：多角色数据范围解析的单一来源用例（ADR-HSF-035）。

各子图用例（land/project/facility）只证明"自己接上了共享实现"；本文件钉规则本身——
包括两套优先级表的既定顺序，以及模块保持无 IO 依赖（可被子图与门禁直接复用）。
"""
import ast
import itertools
import pathlib

import pytest

from hsf_common import scope

ROLES = scope.ROLE_PRIORITY
FACILITY = scope.FACILITY_PRIORITY


def ctx(*roles):
    return {"user_roles": list(roles), "user_id": 7}


def test_land_priority_is_width_descending():
    assert ROLES == ("admin", "town", "village", "coop", "keeper")


def test_facility_priority_keeps_pre_refactor_order():
    """facility 的 keeper/coop 口径互不包含，顺序只决定双持主体走哪条谓词，沿用重构前次序。"""
    assert FACILITY == ("admin", "town", "village", "keeper", "coop")
    assert scope.resolve_role(ctx("keeper", "coop"), FACILITY) == "keeper"
    assert scope.resolve_role(ctx("coop", "keeper"), FACILITY) == "keeper"


@pytest.mark.parametrize("priority", (ROLES, FACILITY))
@pytest.mark.parametrize("roles", [p for n in (2, 3) for p in itertools.permutations(ROLES, n)])
def test_resolution_is_order_independent(priority, roles):
    got = {scope.resolve_role(ctx(*perm), priority) for perm in itertools.permutations(roles)}
    assert len(got) == 1, f"角色集合 {roles} 随顺序解析出多个主角色：{got}"
    assert got.pop() == min(roles, key=priority.index)


@pytest.mark.parametrize("priority", (ROLES, FACILITY))
def test_full_holder_set_resolves_to_admin(priority):
    assert scope.resolve_role(ctx(*ROLES), priority) == "admin"


@pytest.mark.parametrize("roles", ([], ["readonly"], ["ADMIN"], [None], ["admin", "admin"]))
def test_unknown_and_degenerate_sets(roles):
    expected = "admin" if "admin" in roles else ""
    assert scope.resolve_role(ctx(*roles)) == expected


def test_empty_when_no_roles_at_all():
    assert scope.resolve_role({}) == ""
    assert scope.resolve_role({"user_roles": None}) == ""
    assert scope.resolve_role(None) == ""


def test_default_priority_is_the_land_table():
    assert scope.resolve_role(ctx("town", "village")) == scope.resolve_role(
        ctx("town", "village"), ROLES)


def test_has_role_is_membership_only():
    """门禁用 is/has 判定，不涉及宽度——不得被 resolve_role 的"取最宽"替换。"""
    assert scope.has_role(ctx("village", "admin"), "admin") is True
    assert scope.has_role(ctx("village"), "admin") is False
    assert scope.has_role({}, "admin") is False


def test_module_has_no_io_dependency():
    tree = ast.parse(pathlib.Path(scope.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__"}, imported
