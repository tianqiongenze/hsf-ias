"""分页入参钳制——规则单一来源（docs/05 §2.2，ADR-HSF-036）。

一期列表接口分布在 GraphQL 子图（iam/land/project/facility）与 REST（sim/iot/rs/uplink）两侧，
修复前各写各的：`min(size, 100)` 只钳上界（负数会以 `LIMIT -3 OFFSET -3` 进 SQL 变成 1064 语法错误），
rs/uplink 干脆不钳（`?size=100000000` 即全表拉取，是零成本的可用性攻击面）。
本模块只收口"边界换算"这一条规则；上限值仍由各服务按自己的 SDL/接口契约显式传入
（嵌套列表 50、顶层列表 100 是两种不同契约口径，不可混为一谈）。
"""
from __future__ import annotations

# 顶层列表上限（05 号 §2.2；子图 SDL 与 REST 文档同值）
DEFAULT_MAX_SIZE = 100
MIN_SIZE = 1


def clamp_page(page: int, size: int, max_size: int = DEFAULT_MAX_SIZE) -> tuple[int, int]:
    """(page, size) → (≥1, [MIN_SIZE, max_size])：越界静默取边界值，不报错（05 号 §2.2 口径）。

    非整型入参（REST 侧 FastAPI 已按注解强类型转换，GraphQL 侧同理）不做兜底——
    类型层已经保证是 int，这里只负责边界。
    """
    return max(int(page), 1), min(max(int(size), MIN_SIZE), int(max_size))
