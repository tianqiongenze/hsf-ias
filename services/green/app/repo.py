"""gh-green 持久化（P1）：设备/读数/告警/工单写入口（台账 WRITE_ENTRY_FILES 已登记）。"""
from __future__ import annotations

from gh_common import db
from gh_common.paging import clamp_page, clamp_offset


def init_db() -> None:
    db.execute("""
    CREATE TABLE IF NOT EXISTS gh_md.zone(
      zone_code CHAR(16) PRIMARY KEY,
      park_code CHAR(16) NOT NULL,
      name VARCHAR(64) NOT NULL,
      KEY idx_zone_park (park_code)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='棚区'""")
    db.execute("""
    CREATE TABLE IF NOT EXISTS gh_md.house(
      house_code CHAR(16) PRIMARY KEY,
      zone_code CHAR(16) NOT NULL,
      name VARCHAR(64) NOT NULL,
      house_type VARCHAR(20) NOT NULL COMMENT '日光/连栋/拱棚',
      KEY idx_house_zone (zone_code)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='大棚'""")
    db.execute("""
    CREATE TABLE IF NOT EXISTS gh_md.device(
      device_code CHAR(20) PRIMARY KEY,
      park_code CHAR(16) NOT NULL,
      block_code CHAR(16) NULL,
      metric_set TEXT NULL COMMENT '支持指标（逗号分隔，取自 gh_metric 字典）',
      status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
      pwd_salt CHAR(32) NOT NULL,
      pwd_hash CHAR(64) NOT NULL,
      KEY idx_device_park (park_code)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='设备台账'""")
    db.execute("""
    CREATE TABLE IF NOT EXISTS gh_biz.alert_record(
      id BIGINT AUTO_INCREMENT PRIMARY KEY,
      rule_code VARCHAR(32) NOT NULL,
      device_code CHAR(20) NOT NULL,
      metric VARCHAR(32) NOT NULL,
      trig_value DECIMAL(12,3) NOT NULL,
      park_code CHAR(16) NOT NULL,
      state VARCHAR(16) NOT NULL DEFAULT 'OPEN',
      trig_time DATETIME NOT NULL,
      UNIQUE KEY uk_alert_rule_dev (rule_code, device_code, trig_time)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='告警（平台自有，回差状态机写入方）'""")
    db.execute("""
    CREATE TABLE IF NOT EXISTS gh_biz.workorder(
      wo_code CHAR(20) PRIMARY KEY,
      park_code CHAR(16) NOT NULL,
      zone_code CHAR(16) NULL,
      state VARCHAR(16) NOT NULL DEFAULT 'OPEN'
        COMMENT 'OPEN/ACCEPTED/DISPATCHED/RESOLVED/APPROVED',
      assignee_id BIGINT NULL,
      reporter_id BIGINT NOT NULL,
      KEY idx_wo_park (park_code), KEY idx_wo_assignee (assignee_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工单（5 态，docs/30 §2）'""")


def register_device(device_code: str, park_code: str, block_code: str | None,
                    metric_set: str, pwd_hash: str, pwd_salt: str) -> int | None:
    """设备注册（幂等：uk_device_code 冲突 INSERT IGNORE → 0）。口令只落摘要+盐。"""
    return db.execute(
        "INSERT IGNORE INTO gh_md.device(device_code,park_code,block_code,metric_set,"
        "status,pwd_salt,pwd_hash) VALUES (%s,%s,%s,%s,'ACTIVE',%s,%s)",
        (device_code, park_code, block_code, metric_set, pwd_salt, pwd_hash))


def insert_reading(device_code: str, metric: str, value: float, recorded_at: str,
                   quality: str = "OK") -> int:
    return db.execute(
        "INSERT INTO gh_ts.gh_reading(device_code,metric,value,recorded_at,quality)"
        " VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (device_code, metric, value, recorded_at, quality))


def insert_alert(rule_code: str, device_code: str, metric: str, trig_value: float,
                 park_code: str, trig_time: str) -> int | None:
    return db.execute(
        "INSERT IGNORE INTO gh_biz.alert_record(rule_code,device_code,metric,trig_value,"
        "park_code,state,trig_time) VALUES (%s,%s,%s,%s,%s,'OPEN',%s)",
        (rule_code, device_code, metric, trig_value, park_code, trig_time))


def alerts_list(park_code: str | None, state: str | None, page: int, size: int,
                scope: tuple[str, list]) -> dict:
    """告警分页（**scope 必填**——AB-35 判据：不给缺省值，漏传在调用点即 TypeError）。"""
    page, size = clamp_page(page, size)
    where, args = "WHERE 1=1", []
    if park_code:
        where += " AND park_code=%s"; args.append(park_code)
    if state:
        where += " AND state=%s"; args.append(state)
    frag, fargs = scope
    if frag:
        where += f" AND ({frag})"; args.extend(fargs)
    total = db.query(f"SELECT COUNT(*) c FROM gh_biz.alert_record {where}",
                     tuple(args), one=True)["c"]
    offset = clamp_offset(page, size)
    rows = db.query(f"SELECT * FROM gh_biz.alert_record {where} ORDER BY id DESC "
                    "LIMIT %s OFFSET %s", tuple(args) + (size, offset))
    return {"total": int(total), "page": page, "size": size, "items": rows}


def workorder_transition(wo_code: str, action: str, actor_id: int,
                         role: str | None, scope: tuple[str, list]) -> dict:
    """工单 5 态流转：OPEN→ACCEPTED→DISPATCHED→RESOLVED→APPROVED；越权=FORBIDDEN。"""
    from gh_common.web import Exception429
    transitions = {"accept": ("OPEN", "ACCEPTED"), "dispatch": ("ACCEPTED", "DISPATCHED"),
                   "resolve": ("DISPATCHED", "RESOLVED"), "approve": ("RESOLVED", "APPROVED")}
    if action not in transitions:
        raise Exception429("VALIDATION", f"未知流转动作：{action}")
    src, dst = transitions[action]
    wo = db.query("SELECT wo_code,park_code,state,assignee_id FROM gh_biz.workorder "
                  "WHERE wo_code=%s", (wo_code,), one=True)
    if wo is None:
        raise Exception429("NOT_FOUND", f"工单不存在：{wo_code}")
    if wo["state"] != src:
        raise Exception429("VALIDATION", f"状态 {wo['state']} 不可执行 {action}（需 {src}）")
    frag, fargs = scope
    if role != "park_admin":                      # park_admin 全域；其余按范围谓词
        if frag == "1=0" or not frag:
            # 无所辖园区（1=0）或空片段（zone_lead 无派工）→ 视实现而定：空片段=「本范围」，
            # 范围谓词为空集语义已在 scope_where 内保证，这里空片段直接拒绝以免绕过范围
            raise Exception429("FORBIDDEN", "工单不在您的数据范围内")
        chk_where = f"wo_code=%s AND ({frag})"
        chk_args = [wo_code] + list(fargs)
        if db.query(f"SELECT 1 FROM gh_biz.workorder WHERE {chk_where}",
                    tuple(chk_args), one=True) is None:
            raise Exception429("FORBIDDEN", "工单不在您的数据范围内")
    updates, uargs = ["state=%s"], [dst]
    if action == "accept":
        updates.append("assignee_id=%s"); uargs.append(actor_id)
    uargs.append(wo_code)
    db.execute(f"UPDATE gh_biz.workorder SET {', '.join(updates)} WHERE wo_code=%s", tuple(uargs))
    return {"woCode": wo_code, "state": dst}
