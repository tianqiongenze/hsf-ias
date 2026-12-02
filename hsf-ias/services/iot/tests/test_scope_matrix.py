# -*- coding: utf-8 -*-
"""iot 告警/通知读范围矩阵（docs/03 §5.7 / docs/05 §2.4；docs/28 G-10 的告警与通知域）。

`jwt_role` + `scope_where` 是 iot REST 侧唯一的越权收口：告警列表、通知列表、统计都靠它拼
村过滤片段。本文件把这两步钉成可执行断言：角色解析顺序无关且来自 hsf_common.scope、
组织缺失必须返回真正的空集片段、IN(...) 的占位符数与参数数必须一致。
"""
import itertools
import pathlib
import re

import pytest

from app import repo
from hsf_common.scope import FACILITY_PRIORITY, widest_of

TOWN = "350121101"
VILLAGE = "350121101201"
DENY = ("1=0", [])
ALL_ROLES = ("admin", "town", "village", "keeper", "coop")


@pytest.fixture
def org(monkeypatch):
    """party_of 打桩：只控组织码，不碰库（缓存 _org_cache 也一并绕开）。"""
    state = {"code": VILLAGE}

    def _set(code):
        state["code"] = code
        return code

    monkeypatch.setattr(repo, "party_of", lambda uid: {"org_code": state["code"], "role": ""})
    return _set


@pytest.fixture
def villages(monkeypatch):
    table = {}
    monkeypatch.setattr(repo, "_villages_for", lambda role, uid, org_code: list(table.get(role, [])))
    return table


# ── 角色解析 ──────────────────────────────────────────────────────────────
def test_jwt_role_shares_the_common_algorithm():
    """解析表与算法都取自 hsf_common.scope：本文件另断言 iot 不再自带五角色优先级元组。

    只禁"五角色优先级形状"——`NOTIFY_ROLES`（四角色收件面，coop 不写行，D-07-6）不是优先级表，
    属于合法的本域常量，不得被误伤。
    """
    assert widest_of(ALL_ROLES, FACILITY_PRIORITY) == "admin"
    assert widest_of(("coop", "keeper"), FACILITY_PRIORITY) == "keeper"
    src = pathlib.Path(repo.__file__).read_text(encoding="utf-8")
    assert not re.search(r'"admin",\s*"town",\s*"village",\s*"(?:keeper|coop)",\s*"(?:coop|keeper)"', src), \
        "iot 不得再自带角色优先级表（ADR-HSF-035）"
    assert repo.NOTIFY_ROLES == ("admin", "town", "village", "keeper")  # 收件面口径未被顺手改动


@pytest.mark.parametrize("roles", [c for n in (2, 3) for c in itertools.combinations(ALL_ROLES, n)])
def test_jwt_role_ignores_token_role_order(roles):
    got = {repo.jwt_role({"roles": list(perm), "user_id": 1}) for perm in itertools.permutations(roles)}
    assert len(got) == 1, f"同一角色集合按令牌顺序解析出不同角色：{roles} → {got}"
    assert got.pop() == min(roles, key=FACILITY_PRIORITY.index)


@pytest.mark.parametrize("roles", ([], ["readonly"], ["ADMIN"], [None]))
def test_jwt_role_unknown_set_is_none(roles):
    assert repo.jwt_role({"roles": roles, "user_id": 1}) is None


def test_jwt_role_missing_key():
    assert repo.jwt_role({"user_id": 1}) is None


# ── 村过滤片段 ────────────────────────────────────────────────────────────
def test_admin_is_unfiltered(org):
    org(VILLAGE)
    assert repo.scope_where("admin", 11) == ("", [])


def test_town_prefix_and_village_exact(org):
    org(VILLAGE)
    assert repo.scope_where("town", 11) == ("village_code LIKE %s", [TOWN + "%"])
    assert repo.scope_where("village", 11) == ("village_code = %s", [VILLAGE])


@pytest.mark.parametrize("role", ("town", "village"))
def test_missing_org_returns_real_empty_predicate(org, role):
    """回归钉桩：组织缺失时必须整体返回 ("1=0", [])。

    修复前写作 `return f"{col} LIKE %s", [..] if org_code else ("1=0", [])`——三元只绑定到第二个
    元素，实际返回 ("village_code LIKE %s", ("1=0", []))：占位符按字面量 '1=0' 取值且多带一个参数。
    """
    org("")
    assert repo.scope_where(role, 11) == DENY


@pytest.mark.parametrize("role", ("keeper", "coop"))
def test_keeper_and_coop_use_their_own_village_set(villages, org, role):
    org(VILLAGE)
    villages[role] = [VILLAGE, "350121101202"]
    assert repo.scope_where(role, 11) == ("village_code IN (%s,%s)", [VILLAGE, "350121101202"])


@pytest.mark.parametrize("role", ("keeper", "coop"))
def test_keeper_and_coop_without_villages_denied(villages, org, role):
    org(VILLAGE)
    assert repo.scope_where(role, 11) == DENY


@pytest.mark.parametrize("count", (1, 2, 3, 7))
def test_in_placeholder_count_matches_args(villages, org, count):
    """占位符数与参数数必须一致，否则驱动按参数个数校验时整表查询报错。"""
    org(VILLAGE)
    villages["keeper"] = [f"35012110120{i}" for i in range(count)]
    frag, args = repo.scope_where("keeper", 11)
    assert frag.count("%s") == len(args) == count


@pytest.mark.parametrize("role", (None, "", "auditor", "ADMIN"))
def test_unknown_role_denied(org, role):
    org(VILLAGE)
    assert repo.scope_where(role, 11) == DENY


def test_column_argument_is_respected(org):
    org(VILLAGE)
    assert repo.scope_where("village", 11, col="p.village_code") == ("p.village_code = %s", [VILLAGE])
    assert repo.scope_where("auditor", 11, col="f.village_code") == ("1=0", [])


def test_end_to_end_token_to_predicate(org):
    """告警列表的真实链路：JWT roles → jwt_role → scope_where（顺序无关的完整闭环）。"""
    org(VILLAGE)
    for perm in itertools.permutations(["village", "coop", "keeper"]):
        assert repo.scope_where(repo.jwt_role({"roles": list(perm), "user_id": 11}), 11) == \
            ("village_code = %s", [VILLAGE])
