"""gh_common.paging——分页边界钳制单一来源（AB-19 同口径：钳制发生在进 SQL 之前）。"""
from __future__ import annotations

MIN_SIZE = 1
DEFAULT_MAX_SIZE = 100
MAX_OFFSET = 10_000               # 深页上限（防 OFFSET 10^7 拖库）


def clamp_page(page: int, size: int, max_size: int | None = None, max_page: int | None = None) -> tuple[int, int]:
    """(page, size) → 钳制后 (page, size)。page<1 → 1；size<1 → MIN_SIZE；size>max → max。

    max_page：深页防护（缺省按 MAX_OFFSET 折算的页数上限），防 OFFSET 10^7 拖库。
    """
    cap = max_size or DEFAULT_MAX_SIZE
    p = max(1, int(page or 1))
    s = min(max(int(size or MIN_SIZE), MIN_SIZE), cap)
    page_cap = max_page or max(1, MAX_OFFSET // s)
    return min(p, page_cap), s


def clamp_offset(page: int, size: int) -> int:
    """OFFSET = (page-1)*size，且不超过 MAX_OFFSET（深页防护）。"""
    p, s = clamp_page(page, size)
    return min((p - 1) * s, MAX_OFFSET)
