# -*- coding: utf-8 -*-
"""REST 侧分页边界（docs/05 §2.2 / ADR-HSF-036）：/tasks 修复前完全不钳制。

uplink_task 表虽一期体量小，但 `?size=10**9` 与 `?page=0` 的行为与 rs 同类，
且 /tasks 是登录即可访问的读面（06 号 §12.2 受控增量清单里唯一的上报台账接口）。
"""
import pathlib
import sys

sys.path.insert(0, "/srv")  # 容器内 /srv 平铺；本地由 conftest.py 挂路径

import pytest  # noqa: E402


@pytest.fixture
def repo():
    """延迟导入：uplink conftest 每个 collector 都会清 `app` 缓存，模块级导入会让
    `app/metrics.py` 二次执行 → prometheus 重复注册（Duplicated timeseries）。"""
    from app import repo as r
    return r


@pytest.fixture
def sqls(repo, monkeypatch):
    log = []

    def _query(sql, args=(), one=False):
        log.append((sql, tuple(args), bool(one)))
        return {"n": 3} if one else []

    monkeypatch.setattr(repo.db, "query", _query)
    return log


@pytest.mark.parametrize("page,size,limit,offset", [
    (1, 20, 20, 0),
    (0, 20, 20, 0),
    (-3, 20, 20, 0),
    (1, 0, 1, 0),
    (5, -1, 1, 4),
    (2, 10 ** 9, 100, 100),
])
def test_limit_and_offset_bounded(repo, sqls, page, size, limit, offset):
    d = repo.tasks_list(None, page, size)
    row_sql, row_args = [(s, a) for s, a, one in sqls if "LIMIT %s" in s][0]
    assert row_args[-2:] == (limit, offset), f"{row_sql} {row_args}"
    assert d["page"] == max(page, 1) and d["size"] == min(max(size, 1), 100)


def test_state_filter_stays_bound_after_clamp(repo, sqls):
    d = repo.tasks_list("FAILED", 0, 5000)
    row_sql, row_args = [(s, a) for s, a, one in sqls if "LIMIT %s" in s][0]
    assert "state=%s" in row_sql and row_args[0] == "FAILED" and d["total"] == 3


def test_delegates_to_shared_clamp(repo):
    src = pathlib.Path(repo.__file__).read_text(encoding="utf-8")
    assert "from hsf_common.paging import clamp_page" in src, "分页边界须复用单一来源（ADR-HSF-036）"
    assert "min(size" not in src and "max(page" not in src, "不得在子图/仓储内另写一份钳制规则"
