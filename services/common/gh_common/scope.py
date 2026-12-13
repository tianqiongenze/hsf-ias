"""gh_common.scope——角色解析单一来源（CONVENTIONS §3；对齐 ADR-035 形态）。

优先级表/解析算法只许在此定义；子图自定义同名函数即被 static_gate 判红。
"""
from __future__ import annotations

# 数据范围宽度降序：园区管理者最宽 → 作业员最窄
ROLE_PRIORITY = ("park_admin", "zone_lead", "device_admin", "safety_inspector", "operator")

# 告警/通知域口径（与 facility 同表形态；keeper→zone_lead 对应"所辖棚区"）
FACILITY_PRIORITY = ROLE_PRIORITY


def widest_of(roles, priority: tuple[str, ...] = ROLE_PRIORITY) -> str:
    """角色集合 → 按 priority 最靠前的已知角色；无已知角色返回 ""（调用方按空集/deny 处理）。"""
    held = set(roles or [])
    for role in priority:
        if role in held:
            return role
    return ""


def resolve_role(ctx: dict, priority: tuple[str, ...] = ROLE_PRIORITY) -> str:
    """令牌上下文版本（键名 `user_roles`）：数组顺序不参与判定。"""
    return widest_of((ctx or {}).get("user_roles"), priority)


def jwt_role(user: dict, priority: tuple[str, ...] = FACILITY_PRIORITY) -> str | None:
    """REST 通道版本（键名 `roles`）→ 单角色；无已知角色返回 None。"""
    return widest_of((user or {}).get("roles"), priority) or None


def has_role(ctx: dict, name: str) -> bool:
    return name in set((ctx or {}).get("user_roles") or [])
