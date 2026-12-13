"""gh-iam 持久化（P1）：party/审计写入口（台账内，CONVENTIONS §4）。"""
from gh_common import db


def create_party(name: str, phone: str, park_code: str, role: str, password: str) -> int:
    from .security import hash_password, new_salt   # W1-3 补 security 模块
    salt = new_salt()
    return db.execute(
        "INSERT INTO gh_md.party(name,phone,park_code,role,pwd_salt,pwd_hash)"
        " VALUES (%s,%s,%s,%s,%s,%s)",
        (name, phone, park_code, role, salt, hash_password(password or "", salt)))
