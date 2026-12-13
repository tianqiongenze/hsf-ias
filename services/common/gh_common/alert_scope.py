"""gh_common.alert_scope——告警/通知域「角色 → 棚区谓词」单一来源（AB-35 平台侧预防）。

与 HSF 的 hsf_common/alert_scope.py 同构；gh-green 与未来 gh-report 共用，子图只许转发。
"""
from __future__ import annotations

import time

SCOPE_TTL = 60.0
_org_cache: dict[int, tuple[float, dict]] = {}
_zones_cache: dict[str, tuple[float, list]] = {}


def party_of(user_id: int) -> dict:
    """JWT sub → party {org_code, role}（读池直查，缓存 SCOPE_TTL 秒；查不到=无组织）。

    db 模块缺 DSN env 时抛 RuntimeError——本函数不吞：调用方按 fail-closed 处置。
    """
    hit = _org_cache.get(user_id)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    from . import db                  # 延迟导入：单测打桩 db.query 时不必先连池
    row = db.query("SELECT org_code, role FROM gh_md.party WHERE id=%s", (user_id,), one=True) \
        or {"org_code": "", "role": ""}
    _org_cache[user_id] = (time.monotonic() + SCOPE_TTL, row)
    return row


def villages_for(role: str, user_id: int, org_code: str) -> list[str]:
    """zone_lead=所辖棚区所在园区 / safety_inspector=巡查任务覆盖园区（CONVENTIONS §3）。"""
    key = f"{role}:{user_id}"
    hit = _zones_cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    from . import db
    if role == "zone_lead":
        rows = db.query(
            "SELECT DISTINCT z.park_code FROM gh_biz.workorder w "
            "JOIN gh_md.zone z ON w.zone_code = z.zone_code WHERE w.assignee_id=%s",
            (user_id,))
    elif role == "safety_inspector":
        rows = db.query(
            "SELECT DISTINCT park_code FROM gh_md.inspection WHERE inspector_id=%s",
            (user_id,))
    else:
        rows = []
    parks = [r["park_code"] for r in rows if r.get("park_code")]
    _zones_cache[key] = (time.monotonic() + SCOPE_TTL, parks)
    return parks


def scope_where(role: str | None, user_id: int, col: str = "park_code", *,
                org_of=None, villages_of=None) -> tuple[str, list]:
    """按角色生成园区过滤 SQL 片段（park_admin=不过滤）；返回 (fragment, args)。

    未知角色 / 查不到组织 / 所辖园区为空 → `("1=0", [])`——越权查询返回空集，绝不退回不过滤。
    """
    if role == "park_admin":
        return "", []
    org_code = ((org_of or party_of)(user_id) or {}).get("org_code") or ""
    if role == "zone_lead":
        zones = (villages_of or villages_for)(role, user_id, org_code)
        if not zones:
            return "1=0", []
        marks = ",".join(["%s"] * len(zones))
        return f"{col} IN ({marks})", list(zones)
    if role == "device_admin":
        return (f"{col} LIKE %s", [org_code[:9] + "%"]) if org_code else ("1=0", [])
    if role in ("safety_inspector", "operator"):
        zones = (villages_of or villages_for)(role, user_id, org_code)
        if not zones:
            return "1=0", []
        marks = ",".join(["%s"] * len(zones))
        return f"{col} IN ({marks})", list(zones)
    return "1=0", []
