# -*- coding: utf-8 -*-
"""分页钳制单一来源（docs/05 §2.2 / ADR-HSF-036）：边界值、幂等性，且不得有 IO。"""
import ast
import itertools
import pathlib
import sys

import pytest

sys.path.insert(0, "/srv")
_here = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(_here.parent))  # services/common → hsf_common

from hsf_common.paging import DEFAULT_MAX_SIZE, MIN_SIZE, clamp_page  # noqa: E402


@pytest.mark.parametrize("page,size,expected", [
    (1, 20, (1, 20)),
    (0, 20, (1, 20)),
    (-5, 20, (1, 20)),
    (3, 0, (3, MIN_SIZE)),
    (3, -1, (3, MIN_SIZE)),
    (2, DEFAULT_MAX_SIZE, (2, DEFAULT_MAX_SIZE)),
    (2, DEFAULT_MAX_SIZE + 1, (2, DEFAULT_MAX_SIZE)),
    (2, 10 ** 9, (2, DEFAULT_MAX_SIZE)),
])
def test_bounds(page, size, expected):
    assert clamp_page(page, size) == expected


def test_custom_upper_bound_kept_per_endpoint():
    """嵌套列表 50 / 顶层 100 是两种契约口径，上限由调用方显式传入（05 号 §2.2）。"""
    assert clamp_page(1, 999, 50) == (1, 50)
    assert clamp_page(1, 999, 100) == (1, 100)


@pytest.mark.parametrize("page,size", list(itertools.product([-100, -1, 0, 1, 7], [0, 1, 60, 100])))
def test_offset_is_never_negative(page, size):
    """负 LIMIT/OFFSET 是 MySQL 1064：钳制后 (page-1)*size 必须 ≥ 0 且 LIMIT ≥ 1。"""
    p, s = clamp_page(page, size)
    assert (p - 1) * s >= 0
    assert s >= 1


@pytest.mark.parametrize("page,size", [(4, 25), (2, 50), (1, 100)])
def test_clamp_is_idempotent(page, size):
    once = clamp_page(page, size)
    assert clamp_page(*once) == once


def test_no_io_dependency():
    """纯函数：不得引入 db/cache/web 等依赖（否则 REST 侧复用会拖进连接池）。"""
    tree = ast.parse((pathlib.Path(hsf_common_paging_path())).read_text(encoding="utf-8"))
    imported = {n.module.split(".")[0] for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.module}
    imported |= {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert imported <= {"__future__"}, f"paging 只允许纯计算依赖：{imported}"


def hsf_common_paging_path():
    return _here.parent / "hsf_common" / "paging.py"
