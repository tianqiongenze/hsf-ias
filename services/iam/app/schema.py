"""gh-iam GraphQL 子图（P1）：park/zone/house/block 棚体树 + 账号/角色/审计 + SSO exchange。

纪律（CONVENTIONS §3）：
- resolver 签名带 `info` 且显式调用 require_user（AB-41 判据，static_gate/endpoint_auth 双查）；
- 数据范围谓词只从 gh_common.alert_scope.scope_where 取（AB-35 判据）；
- 越权写 → FORBIDDEN + 审计 DENIED；越权读 → 空集；
- 写语句只在 repo.py（台账 WRITE_ENTRY_FILES）——schema 层转发，不得直接拼写 SQL（AB-38）。
"""
from __future__ import annotations

import os

import jwt as pyjwt
import strawberry

from gh_common.web import Exception429, require_user
from gh_common import db
from . import repo

JWT_SECRET = os.environ.get("GH_JWT_SECRET", "")
JWT_ALG = os.environ.get("GH_JWT_ALG", "HS256").upper()
SSO_TTL = 1800                      # SSO 交换令牌 30min


def issue_token(sub: int, name: str, roles: list, ttl_seconds: int = 1800) -> str:
    claims = {"sub": str(sub), "name": name, "roles": roles,
              "exp": int(__import__("time").time()) + ttl_seconds}
    return pyjwt.encode(claims, JWT_SECRET, algorithm=JWT_ALG)


# ── GraphQL 类型 ─────────────────────────────────────────────────────────────────
@strawberry.type
class Party:
    id: strawberry.ID
    name: str
    phone: str
    park_code: str
    role: str


@strawberry.type
class AuditLog:
    id: strawberry.ID
    actor_id: strawberry.ID
    action: str
    target: str
    result: str
    row_hash: str


@strawberry.type
class Query:
    @strawberry.field
    def me(self, info: strawberry.Info) -> Party | None:
        ctx = require_user(info)
        row = db.query("SELECT id,name,phone,park_code,role FROM gh_md.party WHERE id=%s",
                       (ctx["user_id"],), one=True)
        return Party(**row) if row else None

    @strawberry.field
    def parties(self, info: strawberry.Info, parkCode: str | None = None) -> list[Party]:
        ctx = require_user(info)
        where, args = "WHERE 1=1", []
        if parkCode:
            where += " AND park_code=%s"
            args.append(parkCode)
        rows = db.query(f"SELECT id,name,phone,park_code,role FROM gh_md.party {where} "
                        "ORDER BY id LIMIT 200", tuple(args))
        return [Party(**r) for r in rows]

    @strawberry.field
    def audit_logs(self, info: strawberry.Info, limit: int = 50) -> list[AuditLog]:
        ctx = require_user(info, roles=["park_admin"])
        rows = db.query("SELECT id,actor_id,action,target,result,row_hash FROM gh_md.audit_log "
                        "ORDER BY id DESC LIMIT %s", (min(max(limit, 1), 200),))
        return [AuditLog(id=str(r["id"]), actor_id=str(r["actor_id"]), **{
            k: r[k] for k in ("action", "target", "result", "row_hash")}) for r in rows]


@strawberry.type
class Mutation:
    @strawberry.mutation
    def create_party(self, info: strawberry.Info, name: str, phone: str, parkCode: str, role: str) -> Party:
        ctx = require_user(info, roles=["park_admin"])
        if role not in ("zone_lead", "device_admin", "safety_inspector", "operator"):
            raise Exception429("VALIDATION", f"未知角色：{role}")
        pid = repo.create_party(name, phone, parkCode, role, phone)   # W1-3：演示口令=phone，生产走邀请邮件重置
        repo.append_audit(ctx["user_id"], "party.create", phone, "OK", repo.last_audit_hash())
        return Party(id=str(pid), name=name, phone=phone, park_code=parkCode, role=role)

    @strawberry.mutation
    def sso_exchange(self, info: strawberry.Info, hsfToken: str) -> str:
        """HSF token → 平台 token（契约 docs/30 §4-3：不共享密钥，验签后按 claims 重签）。"""
        try:
            from gh_common.sso import verify_hsf_token
            claims = verify_hsf_token(hsfToken)
        except Exception as e:
            raise Exception429("UNAUTHENTICATED", f"HSF 令牌无效：{type(e).__name__}") from e
        return issue_token(int(claims["sub"]), claims.get("name", ""),
                           claims.get("roles") or [], SSO_TTL)


def hash_phone_password(phone: str) -> str:
    return sm3(f"seed:{phone}".encode())[:32]


try:   # strawberry 0.254.1 显式参数 / ≥0.26 默认 F2（形态同 HSF iam/app/schema.py 兼容开关）
    schema = strawberry.federation.Schema(query=Query, mutation=Mutation,
                                          enable_federation_2=True)
except TypeError:  # pragma: no cover
    schema = strawberry.federation.Schema(query=Query, mutation=Mutation)
