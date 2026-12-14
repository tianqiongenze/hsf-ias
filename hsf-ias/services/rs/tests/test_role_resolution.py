# -*- coding: utf-8 -*-
"""rs 的 JWT 角色解析回归钉（ADR-HSF-035 / ADR-HSF-047 第二十轮补）。

rs/app/repo.py 的 jwt_role 曾写 `roles[0]`——按令牌数组顺序取首角色，与 land/project 修过的
同型缺陷一致（ADR-HSF-035），且 docstring 声称"对齐 iot 语义"而实为另一套算法。第二十轮改为
转发 hsf_common.scope.jwt_role；rs 的查询端点目前不按角色过滤（R-38），故本文件只钉解析本身：
顺序无关、未知角色为 None、rs 侧不再自带优先级表。
"""
import itertools
import pathlib
import re

import pytest

from app import repo
from hsf_common.scope import FACILITY_PRIORITY, widest_of

ALL_ROLES = ("admin", "town", "village", "keeper", "coop")


def test_rs_reads_the_shared_resolver():
    assert widest_of(ALL_ROLES, FACILITY_PRIORITY) == "admin"
    assert widest_of(("coop", "keeper"), FACILITY_PRIORITY) == "keeper"


def test_rs_role_resolution_ignores_token_order():
    for n in (2, 3):
        for roles in itertools.combinations(ALL_ROLES, n):
            got = {repo.jwt_role({"roles": list(perm)}) for perm in itertools.permutations(roles)}
            assert len(got) == 1, f"同一角色集合按令牌顺序解析出不同角色：{roles} → {got}"
            assert got.pop() == min(roles, key=FACILITY_PRIORITY.index)


@pytest.mark.parametrize("roles", ([], ["readonly"], [None]))
def test_rs_unknown_role_set_is_none(roles):
    assert repo.jwt_role({"roles": roles}) is None


def test_rs_carries_no_role_priority_table():
    """ADR-HSF-035：五角色优先级表只许在 hsf_common.scope；rs 侧只许转发。"""
    dup = re.compile(r'^\s*def _role_of\b|^\s*(ROLE|FACILITY)_PRIORITY\s*='
                     r'|\(\s*"admin",\s*"town",\s*"village",\s*"(?:keeper|coop)",\s*"(?:coop|keeper)"\s*\)'
                     r'|return roles\[0\]', re.M)
    src = pathlib.Path(repo.__file__).read_text(encoding="utf-8")
    assert not dup.search(src), "rs 不得自带角色优先级表/顺序依赖解析（ADR-HSF-035）"
