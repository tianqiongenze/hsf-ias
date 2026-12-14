"""告警/通知域的「角色 → 村集谓词」——iot REST 与 sim REST 的唯一一份（ADR-HSF-047，05 §2.4 告警行）。

两个服务读的是同一张 `hsf_biz.alert_record` 的同一列 `village_code`，05 §2.4 对它们是同一条
规则：admin 全县 / town 乡内村集 / village 本村 / keeper 所辖设施所在村集 / coop 关联地块所在
村集。这条规则此前只写在 iot 的 repo 里，sim 那一边从来没写——任意村账号不传村码即可读全县
告警与统计（docs/28 AB-35）。同一条规则写两遍的下场已经发生过，所以它只留在这里一份；
各服务的 app 层只许转发（`scripts/static_gate.py`「子图自带告警范围谓词」判定）。

本模块带 IO（读组织表、读派工/地块表、进程内缓存），所以与纯算法的 `hsf_common.scope` 分开放——
后者被单测钉死"import 面只许 __future__"。角色怎么取（`jwt_role`）是纯算法，留在那边。
"""
from __future__ import annotations

import time

SCOPE_TTL = 60.0                       # 组织码与所辖村集的进程内缓存时长（秒）
_org_cache: dict[int, tuple[float, dict]] = {}
_villages_cache: dict[str, tuple[float, list]] = {}


def party_of(user_id: int) -> dict:
    """JWT sub → party {org_code, role}（读池直查，缓存 SCOPE_TTL 秒；查不到按「无组织」处理）。"""
    hit = _org_cache.get(user_id)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    from . import db                  # 延迟导入：单测打桩 db.query 时不必先连上连接池
    row = db.query("SELECT org_code, role FROM hsf_md.party WHERE id=%s", (user_id,), one=True) \
        or {"org_code": "", "role": ""}
    _org_cache[user_id] = (time.monotonic() + SCOPE_TTL, row)
    return row


def villages_for(role: str, user_id: int, org_code: str) -> list[str]:
    """keeper=所辖设施所在村集 / coop=关联地块所在村集（05 §2.4；docs/07 §4.5 同口径）。"""
    key = f"{role}:{user_id}"
    hit = _villages_cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    from . import db
    if role == "keeper":
        rows = db.query(
            "SELECT DISTINCT f.village_code FROM hsf_biz.facility_workorder w "
            "JOIN hsf_md.facility f ON w.facility_code = f.code WHERE w.assignee_id=%s",
            (user_id,))
    elif role == "coop":
        rows = db.query("SELECT DISTINCT village_code FROM hsf_md.land_parcel WHERE holder_id=%s",
                        (user_id,))
    else:
        rows = []
    villages = [r["village_code"] for r in rows if r.get("village_code")]
    _villages_cache[key] = (time.monotonic() + SCOPE_TTL, villages)
    return villages


def scope_where(role: str | None, user_id: int, col: str = "village_code", *,
                org_of=None, villages_of=None) -> tuple[str, list]:
    """按角色生成村过滤 SQL 片段（admin=不过滤）；返回 (fragment, args)，空片段=无过滤。

    未知角色、查不到组织、所辖村集为空，一律返回 `("1=0", [])`——越权查询返回空集（05 §2.4
    越权行），绝不退回「不过滤」。调用方把它与自己的入参过滤做**交集**。
    `org_of`/`villages_of` 供调用方注入查表实现（iot 用它们挂单测打桩点）。
    """
    if role == "admin":
        return "", []
    org_code = ((org_of or party_of)(user_id) or {}).get("org_code") or ""
    if role == "town":
        return (f"{col} LIKE %s", [org_code[:9] + "%"]) if org_code else ("1=0", [])
    if role == "village":
        return (f"{col} = %s", [org_code]) if org_code else ("1=0", [])
    if role in ("keeper", "coop"):
        villages = (villages_of or villages_for)(role, user_id, org_code)
        if not villages:
            return "1=0", []
        marks = ",".join(["%s"] * len(villages))
        return f"{col} IN ({marks})", list(villages)
    return "1=0", []
