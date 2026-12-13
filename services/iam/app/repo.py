"""gh-iam 持久化（P1）：DDL 初始化 + party/审计写入口（台账 WRITE_ENTRY_FILES 已登记）。"""
from __future__ import annotations

from gh_common import db
from .security import hash_password, new_salt

DDL_PARTY = """
CREATE TABLE IF NOT EXISTS gh_md.party(
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(64) NOT NULL,
  phone CHAR(20) NOT NULL,
  park_code CHAR(16) NOT NULL,
  role VARCHAR(32) NOT NULL,
  pwd_salt CHAR(32) NOT NULL,
  pwd_hash CHAR(64) NOT NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_party_phone (phone)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='平台账号（五类角色）'
"""

DDL_AUDIT = """
CREATE TABLE IF NOT EXISTS gh_md.audit_log(
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  actor_id BIGINT NOT NULL,
  action VARCHAR(64) NOT NULL,
  target VARCHAR(128) NOT NULL,
  result VARCHAR(16) NOT NULL,
  prev_hash CHAR(64) NOT NULL,
  row_hash CHAR(64) NOT NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  KEY idx_audit_target (target)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='审计哈希链（CONVENTIONS §3）'
"""


def init_db() -> None:
    db.execute(DDL_PARTY)
    db.execute(DDL_AUDIT)


def create_party(name: str, phone: str, park_code: str, role: str, password: str) -> int:
    salt = new_salt()
    return db.execute(
        "INSERT INTO gh_md.party(name,phone,park_code,role,pwd_salt,pwd_hash)"
        " VALUES (%s,%s,%s,%s,%s,%s)",
        (name, phone, park_code, role, salt, hash_password(password or "", salt)))


def append_audit(actor_id: int, action: str, target: str, result: str, prev_hash: str) -> str:
    from gh_common.crypto import sm3
    row_hash = sm3(f"{prev_hash}|{actor_id}|{action}|{target}|{result}".encode())
    db.execute("INSERT INTO gh_md.audit_log(actor_id,action,target,result,prev_hash,row_hash)"
               " VALUES (%s,%s,%s,%s,%s,%s)",
               (actor_id, action, target, result, prev_hash, row_hash))
    return row_hash


def last_audit_hash() -> str:
    row = db.query("SELECT row_hash FROM gh_md.audit_log ORDER BY id DESC LIMIT 1", one=True)
    return (row or {}).get("row_hash", "")


def verify_audit_chain(limit: int = 200) -> bool:
    """哈希链完整性校验：重算 SM3(prev|actor|action|target|result) 并比对 row_hash。"""
    from gh_common.crypto import sm3
    rows = db.query("SELECT id,actor_id,action,target,result,prev_hash,row_hash "
                    "FROM gh_md.audit_log ORDER BY id ASC LIMIT %s", (limit,))
    for r in rows:
        expect = sm3(f"{r['prev_hash']}|{r['actor_id']}|{r['action']}|{r['target']}|{r['result']}".encode())
        if expect != r["row_hash"]:
            return False
    return True
