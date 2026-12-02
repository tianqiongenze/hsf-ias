"""多角色主体的数据范围角色解析——规则单一来源（ADR-HSF-035，05 号 §2.4）。

这里只放"取哪个角色"的解析算法与各领域声明的优先级顺序；"角色 → SQL 谓词"的映射留在各子图，
因为 keeper/coop 在不同领域的宽度关系并不相同（land 里 keeper=空集窄于 coop=本人权属，
facility 里两者各自指向工单 assignee/reporter，不可比较）。

算法不允许在子图里重写：一旦按令牌 `user_roles` 数组顺序取第一个命中角色，同一主体会因签发顺序
不同而得到不同的可见范围（land/project 曾如此，见 ADR-HSF-035 与 docs/25 §17.7）。
"""
from __future__ import annotations

# 数据范围宽度降序（05 号 §2.4：admin 全县 / town 乡内村集 / village 本村 / coop 本人权属 / keeper 空集）
ROLE_PRIORITY = ("admin", "town", "village", "coop", "keeper")

# facility/iot：keeper（本人被派工单）与 coop（本人上报）互不包含，顺序仅决定双持主体的口径，
# 保持两处重构前的既有行为（keeper 先于 coop），不代表宽度排序。
FACILITY_PRIORITY = ("admin", "town", "village", "keeper", "coop")


def widest_of(roles, priority: tuple[str, ...] = ROLE_PRIORITY) -> str:
    """角色集合 → 按 priority 最靠前的已知角色；无已知角色返回 ""（调用方按空集/deny 处理）。"""
    held = set(roles or [])
    for role in priority:
        if role in held:
            return role
    return ""


def resolve_role(ctx: dict, priority: tuple[str, ...] = ROLE_PRIORITY) -> str:
    """令牌上下文版本（键名 `user_roles`）：数组顺序不参与判定（ADR-HSF-035）。"""
    return widest_of((ctx or {}).get("user_roles"), priority)


def has_role(ctx: dict, name: str) -> bool:
    return name in set((ctx or {}).get("user_roles") or [])
