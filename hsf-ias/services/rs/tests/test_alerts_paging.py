# -*- coding: utf-8 -*-
"""REST 侧分页边界（docs/05 §2.2 / ADR-HSF-036）：/alerts 修复前完全不钳制。

`?size=100000000` 会以 `LIMIT 100000000` 直查 alert_record（全表拉取，零成本可用性攻击面），
`?page=0` 会以 `OFFSET -20` 触发 MySQL 1064。钳制后两者都落到边界值。
"""
import os
import pathlib
import sys

sys.path.insert(0, "/srv")
_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_here))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(_here)), "common"))

import pytest  # noqa: E402

from app import repo  # noqa: E402


@pytest.fixture
def sqls(monkeypatch):
    log = []

    def _query(sql, args=(), one=False):
        log.append((sql, tuple(args), bool(one)))
        return {"n": 12} if one else []

    monkeypatch.setattr(repo.db, "query", _query)
    return log


@pytest.mark.parametrize("page,size,limit,offset", [
    (1, 20, 20, 0),
    (0, 20, 20, 0),
    (-5, 20, 20, 0),
    (1, 0, 1, 0),
    (2, -7, 1, 1),
    (3, 10 ** 9, 100, 200),
    (1, 100, 100, 0),
    (1, 101, 100, 0),
])
def test_limit_and_offset_bounded(sqls, page, size, limit, offset):
    d = repo.alerts_list("RULE_NDVIFALL", page, size, None)
    assert (d["page"], d["size"]) == (max(page, 1), min(max(size, 1), 100))
    row_sql, row_args = [(s, a) for s, a, one in sqls if "LIMIT %s" in s][0]
    assert row_args[-2:] == (limit, offset), f"{row_sql} {row_args}"


def test_response_echoes_clamped_page(sqls):
    d = repo.alerts_list("RULE_NDVIFALL", 0, 5000, None)
    assert d == {"total": 12, "page": 1, "size": 100, "items": []}


def test_delegates_to_shared_clamp():
    src = pathlib.Path(repo.__file__).read_text(encoding="utf-8")
    assert "from hsf_common.paging import clamp_page" in src, "分页边界须复用单一来源（ADR-HSF-036）"
    assert "min(size" not in src and "max(page" not in src, "不得在子图/仓储内另写一份钳制规则"
